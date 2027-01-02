from __future__ import annotations

import abc
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.http.request import HttpRequest
from rest_framework.request import Request
from sentry_sdk import traces

from sentry import features, roles
from sentry.api.exceptions import DataSecrecyError
from sentry.auth.deprecated_scope_translation import translate_deprecated_scopes
from sentry.auth.principal import acting_user_id, has_user, require_user
from sentry.auth.scope_declaration import check_scope_declaration, check_scope_declarations
from sentry.auth.services.access.service import access_service
from sentry.auth.services.auth import AuthenticatedToken, RpcAuthState, RpcMemberSsoState
from sentry.auth.staff import is_active_staff
from sentry.auth.superuser import (
    Superuser,
    get_superuser_access_expiry,
    get_superuser_scopes,
    is_active_superuser,
    resolve_superuser_access,
)
from sentry.auth.system import is_system_auth
from sentry.constants import ATTACHMENT_SCOPES, ObjectStatus
from sentry.data_secrecy.logic import should_allow_superuser_access
from sentry.demo_mode.utils import get_readonly_scopes, is_demo_mode_enabled, is_demo_org
from sentry.models.apiscopes import add_scope_hierarchy
from sentry.models.organization import Organization, role_meets_attachments_role
from sentry.models.organizationmember import OrganizationMember
from sentry.models.organizationmemberteam import OrganizationMemberTeam
from sentry.models.project import Project
from sentry.models.team import Team, TeamStatus
from sentry.organizations.services.organization import (
    RpcOrganization,
    RpcOrganizationAccessContext,
    RpcOrganizationResourceIds,
    RpcTeamMember,
    RpcUserOrganizationContext,
    organization_service,
)
from sentry.organizations.services.organization.resources import get_active_resource_ids
from sentry.organizations.services.organization.serial import summarize_member
from sentry.roles import organization_roles
from sentry.roles.manager import OrganizationRole, TeamRole
from sentry.seer.agent_token import is_agent_auth
from sentry.sentry_apps.models.sentry_app import SentryApp
from sentry.service_accounts.auth import is_service_account_auth
from sentry.service_accounts.models import (
    ServiceAccount,
    ServiceAccountProjectReplica,
    ServiceAccountReplica,
)
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.silo.base import SiloMode
from sentry.types.request import _HttpRequestWithUser
from sentry.users.models.user import User
from sentry.users.services.user import RpcUser
from sentry.users.services.user.service import user_service
from sentry.utils import metrics
from sentry.viewer_context import SuperuserAccess, set_viewer_context_superuser

__all__ = (
    "from_user",
    "from_member",
    "DEFAULT",
    "from_user_and_rpc_user_org_context",
    "from_rpc_member",
)


def has_role_in_organization(role: str, organization: Organization, user_id: int) -> bool:
    query = OrganizationMember.objects.filter(
        user_is_active=True,
        user_id=user_id,
        organization_id=organization.id,
        role=role,
    )
    return query.exists()


def should_prefetch_organization_resources(request: HttpRequest | Request) -> bool:
    """Prefetch org-wide IDs in control; members have IDs and cells can query locally."""
    if SiloMode.get_current_mode() != SiloMode.CONTROL:
        return False
    if isinstance(request.auth, AuthenticatedToken) and request.auth.superuser is not None:
        return True
    if is_agent_auth(request.auth) or is_system_auth(request.auth):
        return False
    return bool(
        request.user.is_sentry_app
        or is_active_superuser(request)
        or (request.auth is not None and not request.user.is_authenticated)
    )


def get_organization_access_context(
    request: HttpRequest | Request, *, organization_id: int
) -> RpcOrganizationAccessContext | None:
    return organization_service.get_access_context(
        organization_id=organization_id,
        user_id=acting_user_id(request.user),
        include_resource_ids=should_prefetch_organization_resources(request),
    )


class Access(abc.ABC):
    @property
    @abc.abstractmethod
    def sso_is_valid(self) -> bool:
        pass

    @property
    @abc.abstractmethod
    def requires_sso(self) -> bool:
        pass

    @property
    def can_skip_sso(self) -> bool:
        """
        The organization requires SSO, but this owner may continue without it. Browser
        sessions must choose to: check them with `auth.must_complete_sso`.
        """
        return False

    @property
    @abc.abstractmethod
    def has_open_membership(self) -> bool:
        pass

    @property
    @abc.abstractmethod
    def has_global_access(self) -> bool:
        pass

    @property
    @abc.abstractmethod
    def scopes(self) -> frozenset[str]:
        pass

    @property
    @abc.abstractmethod
    def permissions(self) -> frozenset[str]:
        pass

    # TODO(cathy): remove this
    @property
    @abc.abstractmethod
    def role(self) -> str | None:
        pass

    @property
    @abc.abstractmethod
    def team_ids_with_membership(self) -> frozenset[int]:
        pass

    @property
    @abc.abstractmethod
    def accessible_team_ids(self) -> frozenset[int]:
        pass

    @property
    @abc.abstractmethod
    def project_ids_with_team_membership(self) -> frozenset[int]:
        pass

    @property
    @abc.abstractmethod
    def accessible_project_ids(self) -> frozenset[int]:
        pass

    @property
    def is_integration_token(self) -> bool:
        return False

    def has_permission(self, permission: str) -> bool:
        """
        Return bool representing if the user has the given permission.
        >>> access.has_permission('broadcasts.admin')
        """
        return permission in self.permissions

    def has_scope(self, scope: str) -> bool:
        """
        Return bool representing if the user has the given scope.
        >>> access.has_project('org:read')
        """
        check_scope_declaration(scope)
        return scope in self.scopes

    def would_have_scope_with_added_auth_scope(self, scope: str) -> bool:
        """Whether adding ``scope`` to the current auth scope cap would grant it."""
        check_scope_declaration(scope)
        return False

    def would_have_project_scope_with_added_auth_scope(self, project: Project, scope: str) -> bool:
        """Whether adding ``scope`` to the current auth scope cap would grant it for a project."""
        check_scope_declaration(scope)
        return False

    def get_organization_role(self) -> OrganizationRole | None:
        if self.role is not None:
            return organization_roles.get(self.role)
        return None

    @abc.abstractmethod
    def has_role_in_organization(
        self, role: str, organization: Organization, user_id: int | None
    ) -> bool:
        pass

    @abc.abstractmethod
    def has_team_access(self, team: Team) -> bool:
        """
        Return bool representing if a user should have access to information for the given team.
        >>> access.has_team_access(team)
        """

    @abc.abstractmethod
    def has_team_scope(self, team: Team, scope: str) -> bool:
        pass

    def has_team_membership(self, team: Team) -> bool:
        return team.id in self.team_ids_with_membership

    @abc.abstractmethod
    def get_team_role(self, team: Team) -> TeamRole | None:
        pass

    @abc.abstractmethod
    def has_project_access(self, project: Project) -> bool:
        """
        Return bool representing if a user should have access to information for the given project.
        >>> access.has_project_access(project)
        """
        raise NotImplementedError

    def has_projects_access(self, projects: Iterable[Project]) -> bool:
        """
        Returns bool representing if a user should have access to every requested project
        """
        return all([self.has_project_access(project) for project in projects])

    def has_project_membership(self, project: Project) -> bool:
        """
        Return bool representing if a user has explicit membership for the given project.
        >>> access.has_project_membership(project)
        """
        return project.id in self.project_ids_with_team_membership

    def has_project_scope(self, project: Project, scope: str) -> bool:
        """
        Return bool representing if a user should have access with the given scope to information
        for the given project.

        >>> access.has_project_scope(project, 'project:read')
        """
        return self.has_any_project_scope(project, [scope])

    @abc.abstractmethod
    def has_any_project_scope(self, project: Project, scopes: Collection[str]) -> bool:
        pass


MEMBERSHIP_SCOPE_REPLACEMENTS = {
    "member:read": "membership:read",
    "member:write": "membership:write",
    "member:invite": "membership:invite",
    "member:admin": "membership:admin",
}


def has_member_scope(access: Access, member_scope: str) -> bool:
    """Whether `access` holds `member_scope` or the membership scope that replaces it.

    Use for in-code member scope checks, so a token holding only membership scopes gets the
    same treatment as one holding the member scopes they replace.
    """
    return access.has_scope(member_scope) or access.has_scope(
        MEMBERSHIP_SCOPE_REPLACEMENTS[member_scope]
    )


def _intersect_member_and_token_scopes(
    member_scopes: Collection[str], token_scopes: Iterable[str] | None
) -> frozenset[str]:
    member_scopes = frozenset(member_scopes)
    if token_scopes is None:
        return member_scopes

    token_scopes = frozenset(token_scopes)
    token_only_scopes = token_scopes & settings.SENTRY_TOKEN_ONLY_SCOPES

    return (token_scopes & member_scopes) | token_only_scopes


@dataclass
class DbAccess(Access):
    # TODO(dcramer): this is still a little gross, and ideally backend access
    # would be based on the same scopes as API access so there's clarity in
    # what things mean

    sso_is_valid: bool = False
    requires_sso: bool = False
    can_skip_sso: bool = False
    has_open_membership: bool = False

    # if has_global_access is True, then any project
    # matching organization_id is valid. This is used for
    # both `organization.allow_joinleave` and to indicate
    # that the role is global / a user is an active superuser
    has_global_access: bool = False

    scopes: frozenset[str] = frozenset()
    scopes_upper_bound: frozenset[str] | None = None
    permissions: frozenset[str] = frozenset()

    _member: OrganizationMember | None = None

    # TODO(cathy): remove this
    @property
    def role(self) -> str | None:
        return self._member.role if self._member else None

    def would_have_scope_with_added_auth_scope(self, scope: str) -> bool:
        check_scope_declaration(scope)
        if self._member is None or self.scopes_upper_bound is None:
            return False
        candidate_scopes = _intersect_member_and_token_scopes(
            self._member.get_scopes(), self.scopes_upper_bound | {scope}
        )
        return scope in add_scope_hierarchy(list(candidate_scopes))

    @cached_property
    def _team_memberships(self) -> Mapping[Team, OrganizationMemberTeam]:
        if self._member is None:
            return {}
        return {
            omt.team: omt
            for omt in OrganizationMemberTeam.objects.filter(
                organizationmember=self._member, is_active=True, team__status=TeamStatus.ACTIVE
            ).select_related("team")
        }

    @cached_property
    def team_ids_with_membership(self) -> frozenset[int]:
        """Return the IDs of teams in which the user has actual membership.

        This represents the set of all teams for which `has_team_membership` returns
        true. Use that method where possible and use this property only when you need
        to iterate or query for all such teams.

        Compare to accessible_team_ids, which is equal to this property in the
        typical case but represents a superset of IDs in case of superuser access.
        """
        return frozenset(team.id for team in self._team_memberships.keys())

    @property
    def accessible_team_ids(self) -> frozenset[int]:
        """Return the IDs of teams to which the user has access.

        This represents the set of all teams for which `has_team_access` returns
        true. Use that method where possible and use this property only when you need
        to iterate or query for all such teams.
        """
        return self.team_ids_with_membership

    @cached_property
    def project_ids_with_team_membership(self) -> frozenset[int]:
        """Return the IDs of projects to which the user has access via actual team membership.

        This represents the set of all projects for which `has_project_membership`
        returns true. Use that method where possible and use this property only when
        you need to iterate or query for all such teams.

        Compare to accessible_project_ids, which is equal to this property in the
        typical case but represents a superset of IDs in case of superuser access.
        """
        teams = self._team_memberships.keys()
        if not teams:
            return frozenset()

        with traces.start_span(
            name="get_project_access_in_teams",
            attributes={"sentry.op": "get_project_access_in_teams"},
        ) as span:
            projects = frozenset(
                Project.objects.filter(status=ObjectStatus.ACTIVE, teams__in=teams)
                .distinct()
                .values_list("id", flat=True)
            )
            span.set_attribute("Project Count", len(projects))
            span.set_attribute("Team Count", len(teams))

        return projects

    @property
    def accessible_project_ids(self) -> frozenset[int]:
        """Return the IDs of projects to which the user has access.

        This represents the set of all teams for which `has_project_access` returns
        true. Use that method where possible and use this property only when you need
        to iterate or query for all such teams.
        """
        return self.project_ids_with_team_membership

    def has_role_in_organization(
        self, role: str, organization: Organization, user_id: int | None
    ) -> bool:
        if self._member and self._member.user_id is not None:
            return has_role_in_organization(
                role=role, organization=organization, user_id=self._member.user_id
            )
        return False

    def has_team_scope(self, team: Team, scope: str) -> bool:
        """
        Return bool representing if a user should have access with the given scope to information
        for the given team.

        >>> access.has_team_scope(team, 'team:read')
        """
        check_scope_declaration(scope)
        if not self.has_team_access(team):
            return False
        if self.has_scope(scope):
            return True

        membership = self._team_memberships.get(team)
        if not membership:
            return False

        team_scopes = membership.get_scopes()
        if self.scopes_upper_bound:
            team_scopes = team_scopes & self.scopes_upper_bound

        if membership and scope in team_scopes:
            metrics.incr(
                "team_roles.pass_by_team_scope",
                tags={"team_role": membership.role, "scope": scope},
            )
            return True
        return False

    def get_team_role(self, team: Team) -> TeamRole | None:
        team_member = self._team_memberships.get(team)
        if team_member:
            return team_member.get_team_role()
        else:
            return None

    def has_any_project_scope(self, project: Project, scopes: Collection[str]) -> bool:
        """
        Represent if a user should have access with any one of the given scopes to
        information for the given project.

        For performance's sake, prefer this over multiple calls to `has_project_scope`.
        """
        check_scope_declarations(scopes)
        if not self.has_project_access(project):
            return False
        if any(self.has_scope(scope) for scope in scopes):
            return True

        if self._member and features.has("organizations:team-roles", self._member.organization):
            with traces.start_span(
                name="check_access_for_all_project_teams",
                attributes={"sentry.op": "check_access_for_all_project_teams"},
            ) as span:
                memberships = [
                    self._team_memberships[team]
                    for team in project.teams.all()
                    if team in self._team_memberships
                ]
                span.set_attribute("organization", self._member.organization.id)
                span.set_attribute("organization.slug", self._member.organization.slug)
                span.set_attribute("membership_count", len(memberships))

            for membership in memberships:
                team_scopes = membership.get_scopes()
                if self.scopes_upper_bound:
                    team_scopes = team_scopes & self.scopes_upper_bound

                for scope in scopes:
                    if scope in team_scopes:
                        metrics.incr(
                            "team_roles.pass_by_project_scope",
                            tags={"team_role": membership.role, "scope": scope},
                        )
                        return True
        return False


@dataclass
class SingularRpcAccessOrgOptimization:
    access: RpcBackedAccess


def maybe_singular_rpc_access_org_context(
    access: Access, org_ids: set[int]
) -> SingularRpcAccessOrgOptimization | None:
    if (
        isinstance(access, RpcBackedAccess)
        and len(org_ids) == 1
        and access.rpc_user_organization_context.organization.id in org_ids
    ):
        return SingularRpcAccessOrgOptimization(access)
    return None


maybe_singular_api_access_org_context = maybe_singular_rpc_access_org_context


@dataclass
class RpcBackedAccess(Access):
    rpc_user_organization_context: RpcUserOrganizationContext
    scopes_upper_bound: frozenset[str] | None
    auth_state: RpcAuthState

    # TODO: remove once getsentry has updated to use the new names.
    @property
    def api_user_organization_context(self) -> RpcUserOrganizationContext:
        return self.rpc_user_organization_context

    @cached_property
    def permissions(self) -> frozenset[str]:
        return frozenset(self.auth_state.permissions)

    @property
    def sso_is_valid(self) -> bool:
        return self.auth_state.sso_state.is_valid

    @property
    def requires_sso(self) -> bool:
        return self.auth_state.sso_state.is_required

    @property
    def can_skip_sso(self) -> bool:
        return self.auth_state.sso_state.can_skip

    @property
    def has_open_membership(self) -> bool:
        return self.rpc_user_organization_context.organization.flags.allow_joinleave

    @property
    def has_global_access(self) -> bool:
        if self.has_open_membership:
            return True

        if (
            self.rpc_user_organization_context.member
            and roles.get(self.rpc_user_organization_context.member.role).is_global
        ):
            return True

        return False

    @cached_property
    def scopes(self) -> frozenset[str]:
        if self.rpc_user_organization_context.member is None:
            return frozenset(self.scopes_upper_bound or [])

        if self.scopes_upper_bound is None:
            return frozenset(self.rpc_user_organization_context.member.scopes)

        return _intersect_member_and_token_scopes(
            self.rpc_user_organization_context.member.scopes,
            self.scopes_upper_bound,
        )

    def would_have_scope_with_added_auth_scope(self, scope: str) -> bool:
        check_scope_declaration(scope)
        member = self.rpc_user_organization_context.member
        if member is None or self.scopes_upper_bound is None:
            return False
        candidate_scopes = _intersect_member_and_token_scopes(
            member.scopes, self.scopes_upper_bound | {scope}
        )
        return scope in add_scope_hierarchy(list(candidate_scopes))

    def would_have_project_scope_with_added_auth_scope(self, project: Project, scope: str) -> bool:
        """
        Return whether adding a scope to the token would grant access for this project.

        Check both organization-level scopes and scopes from the member's role on
        a project team. This does not modify the token or access instance.
        """
        if not self.has_project_access(project):
            return False
        if self.would_have_scope_with_added_auth_scope(scope):
            return True

        # Team roles can only grant project scopes for member-backed token access.
        member = self.rpc_user_organization_context.member
        if (
            member is None
            or self.scopes_upper_bound is None
            or not features.has(
                "organizations:team-roles", self.rpc_user_organization_context.organization
            )
        ):
            return False

        # A role on any team linked to the project may grant the requested scope...
        project_team_ids = set(project.teams.values_list("id", flat=True))
        return any(
            member_team.role
            and member_team.team_id in project_team_ids
            and scope in member_team.role.scopes
            for member_team in member.member_teams
        )

    # TODO(cathy): remove this
    @property
    def role(self) -> str | None:
        if self.rpc_user_organization_context.member is None:
            return None
        return self.rpc_user_organization_context.member.role

    def has_role_in_organization(
        self, role: str, organization: Organization, user_id: int | None
    ) -> bool:
        member = self.rpc_user_organization_context.member
        if member and member.user_id:
            return has_role_in_organization(
                role=role, organization=organization, user_id=member.user_id
            )
        return False

    @cached_property
    def team_ids_with_membership(self) -> frozenset[int]:
        if self.rpc_user_organization_context.member is None:
            return frozenset()
        return frozenset(
            mt.team_id for mt in self.rpc_user_organization_context.member.member_teams
        )

    @cached_property
    def accessible_team_ids(self) -> frozenset[int]:
        return self.team_ids_with_membership

    @cached_property
    def project_ids_with_team_membership(self) -> frozenset[int]:
        if self.rpc_user_organization_context.member is None:
            return frozenset()
        return frozenset(self.rpc_user_organization_context.member.project_ids)

    @cached_property
    def accessible_project_ids(self) -> frozenset[int]:
        return self.project_ids_with_team_membership

    def has_team_access(self, team: Team) -> bool:
        if team.status != TeamStatus.ACTIVE:
            return False
        if (
            self.has_global_access
            and self.rpc_user_organization_context.organization.id == team.organization_id
        ):
            return True
        return team.id in self.team_ids_with_membership

    def get_team_membership(self, team_id: int) -> RpcTeamMember | None:
        if self.rpc_user_organization_context.member is None:
            return None

        for team_membership in self.rpc_user_organization_context.member.member_teams:
            if team_membership.team_id == team_id:
                return team_membership
        return None

    def has_team_scope(self, team: Team, scope: str) -> bool:
        check_scope_declaration(scope)
        if not self.has_team_access(team):
            return False
        if self.has_scope(scope):
            return True

        if self.rpc_user_organization_context.member is None:
            return False

        team_membership = self.get_team_membership(team.id)
        if not team_membership:
            return False

        team_scopes = frozenset(team_membership.scopes)
        if self.scopes_upper_bound:
            team_scopes = team_scopes & self.scopes_upper_bound

        if scope in team_scopes:
            metrics.incr(
                "team_roles.pass_by_team_scope",
                tags={"team_role": f"{team_membership.role}", "scope": scope},
            )
            return True
        return False

    def get_team_role(self, team: Team) -> TeamRole | None:
        team_member = self.get_team_membership(team.id)
        if team_member:
            return team_member.role
        return None

    def has_project_access(self, project: Project) -> bool:
        if project.status != ObjectStatus.ACTIVE:
            return False
        if (
            self.has_global_access
            and self.rpc_user_organization_context.member
            and self.rpc_user_organization_context.organization.id == project.organization_id
        ):
            return True
        return project.id in self.project_ids_with_team_membership

    def has_any_project_scope(self, project: Project, scopes: Collection[str]) -> bool:
        """
        Represent if a user should have access with any one of the given scopes to
        information for the given project.

        For performance's sake, prefer this over multiple calls to `has_project_scope`.
        """
        check_scope_declarations(scopes)
        if not self.has_project_access(project):
            return False
        if any(self.has_scope(scope) for scope in scopes):
            return True

        if self.rpc_user_organization_context.member and features.has(
            "organizations:team-roles", self.rpc_user_organization_context.organization
        ):
            with traces.start_span(
                name="check_access_for_all_project_teams",
                attributes={"sentry.op": "check_access_for_all_project_teams"},
            ) as span:
                project_teams_id = set(project.teams.values_list("id", flat=True))
                orgmember_teams = self.rpc_user_organization_context.member.member_teams
                span.set_attribute(
                    "organization", self.rpc_user_organization_context.organization.id
                )
                span.set_attribute(
                    "organization.slug", self.rpc_user_organization_context.organization.slug
                )
                span.set_attribute("membership_count", len(orgmember_teams))

            for member_team in orgmember_teams:
                if not member_team.role:
                    continue
                if member_team.team_id not in project_teams_id:
                    continue

                # The serialized scopes, unlike the role's, have the member's settings applied.
                team_scopes = frozenset(member_team.scopes)
                if self.scopes_upper_bound:
                    team_scopes = team_scopes & self.scopes_upper_bound

                for scope in scopes:
                    if scope in team_scopes:
                        metrics.incr(
                            "team_roles.pass_by_project_scope",
                            tags={"team_role": f"{member_team.role.id}", "scope": scope},
                        )
                        return True
        return False


def _wrap_scopes(scopes_upper_bound: Iterable[str] | None) -> frozenset[str] | None:
    if scopes_upper_bound is not None:
        return frozenset(scopes_upper_bound)
    return None


class OrganizationMemberAccess(DbAccess):
    def __init__(
        self,
        member: OrganizationMember,
        scopes: Iterable[str],
        permissions: Iterable[str],
        scopes_upper_bound: Iterable[str] | None,
    ) -> None:
        auth_state = access_service.get_user_auth_state(
            organization_id=member.organization_id,
            is_superuser=False,
            is_staff=False,
            org_member=summarize_member(member),
            user_id=member.user_id,
        )
        sso_state = auth_state.sso_state
        has_global_access = (
            bool(member.organization.flags.allow_joinleave) or roles.get(member.role).is_global
        )

        super().__init__(
            _member=member,
            sso_is_valid=sso_state.is_valid,
            requires_sso=sso_state.is_required,
            can_skip_sso=sso_state.can_skip,
            has_global_access=has_global_access,
            scopes=frozenset(scopes),
            permissions=frozenset(permissions),
            scopes_upper_bound=_wrap_scopes(scopes_upper_bound),
        )

    def has_team_access(self, team: Team) -> bool:
        assert self._member is not None
        if team.status != TeamStatus.ACTIVE:
            return False
        if self.has_global_access and self._member.organization.id == team.organization_id:
            return True
        return team.id in self.team_ids_with_membership

    def has_project_access(self, project: Project) -> bool:
        assert self._member is not None
        if project.status != ObjectStatus.ACTIVE:
            return False
        if self.has_global_access and self._member.organization.id == project.organization_id:
            return True
        return project.id in self.project_ids_with_team_membership


class OrganizationGlobalAccess(DbAccess):
    """Access to all an organization's teams and projects."""

    def __init__(
        self, organization: Organization | int, scopes: Iterable[str], **kwargs: Any
    ) -> None:
        self._organization_id = (
            organization.id if isinstance(organization, Organization) else organization
        )
        super().__init__(has_global_access=True, scopes=frozenset(scopes), **kwargs)

    def has_team_access(self, team: Team) -> bool:
        return bool(
            team.organization_id == self._organization_id and team.status == TeamStatus.ACTIVE
        )

    def has_project_access(self, project: Project) -> bool:
        return bool(
            project.organization_id == self._organization_id
            and project.status == ObjectStatus.ACTIVE
        )

    @cached_property
    def accessible_team_ids(self) -> frozenset[int]:
        return frozenset(
            Team.objects.filter(
                organization_id=self._organization_id, status=TeamStatus.ACTIVE
            ).values_list("id", flat=True)
        )

    @cached_property
    def accessible_project_ids(self) -> frozenset[int]:
        return frozenset(
            Project.objects.filter(
                organization_id=self._organization_id, status=ObjectStatus.ACTIVE
            ).values_list("id", flat=True)
        )


class ServiceAccountAccess(DbAccess):
    """
    A service account's access to its organization. It has no membership, so its
    scopes are the account's own. With `all_projects` it reaches every active project
    in the org. Without it, it reaches only the active projects linked to the
    account. It never reaches teams, and it can't create projects for now. Open
    membership is a setting for people, so it doesn't apply.

    `has_global_access` stays False even with `all_projects`: callers read it as
    org-wide access, including team and member actions, not only projects.
    """

    def __init__(
        self,
        *,
        service_account_id: int,
        organization_id: int,
        scopes: Iterable[str],
        all_projects: bool,
    ) -> None:
        self._service_account_id = service_account_id
        self._organization_id = organization_id
        self._all_projects = all_projects
        super().__init__(sso_is_valid=True, scopes=frozenset(scopes))

    @property
    def organization_id(self) -> int:
        return self._organization_id

    @property
    def has_all_projects(self) -> bool:
        """Whether the account explicitly has access to current and future active projects."""
        return self._all_projects

    def has_team_access(self, team: Team) -> bool:
        return False

    def has_project_access(self, project: Project) -> bool:
        if (
            project.organization_id != self._organization_id
            or project.status != ObjectStatus.ACTIVE
        ):
            return False
        return self._all_projects or project.id in self.accessible_project_ids

    @cached_property
    def project_ids_with_team_membership(self) -> frozenset[int]:
        # With no teams, the account's project links stand in for membership, so
        # endpoints that default to "my projects" see the projects it can reach.
        return self.accessible_project_ids

    @cached_property
    def accessible_team_ids(self) -> frozenset[int]:
        return frozenset()

    @cached_property
    def accessible_project_ids(self) -> frozenset[int]:
        if self._all_projects:
            return frozenset(
                Project.objects.filter(
                    organization_id=self._organization_id, status=ObjectStatus.ACTIVE
                ).values_list("id", flat=True)
            )
        # A replica link can briefly outlive a transfer of its project to another org.
        return frozenset(
            ServiceAccountProjectReplica.objects.filter(
                service_account__service_account_id=self._service_account_id,
                project__organization_id=self._organization_id,
                project__status=ObjectStatus.ACTIVE,
            ).values_list("project_id", flat=True)
        )


class ApiBackedOrganizationGlobalAccess(RpcBackedAccess):
    """Access to all an organization's teams and projects."""

    def __init__(
        self,
        *,
        rpc_user_organization_context: RpcUserOrganizationContext,
        auth_state: RpcAuthState,
        scopes: Iterable[str] | None,
    ):
        super().__init__(
            rpc_user_organization_context=rpc_user_organization_context,
            auth_state=auth_state,
            scopes_upper_bound=_wrap_scopes(scopes),
        )

    @cached_property
    def scopes(self) -> frozenset[str]:
        return frozenset(self.scopes_upper_bound or [])

    @property
    def has_global_access(self) -> bool:
        return True

    def has_team_access(self, team: Team) -> bool:
        return bool(
            team.organization_id == self.rpc_user_organization_context.organization.id
            and team.status == TeamStatus.ACTIVE
        )

    def has_project_access(self, project: Project) -> bool:
        return bool(
            project.organization_id == self.rpc_user_organization_context.organization.id
            and project.status == ObjectStatus.ACTIVE
        )

    @cached_property
    def _resource_ids(self) -> RpcOrganizationResourceIds:
        context = self.rpc_user_organization_context
        if isinstance(context, RpcOrganizationAccessContext):
            if context.resource_ids is not None:
                return context.resource_ids
            assert SiloMode.get_current_mode() != SiloMode.CONTROL, (
                "Org-wide control access requires prefetched resource IDs"
            )
        if SiloMode.get_current_mode() == SiloMode.CONTROL:
            # Preserve full-context callers until their providers migrate to access contexts.
            return RpcOrganizationResourceIds(
                project_ids=[
                    p.id for p in context.organization.projects if p.status == ObjectStatus.ACTIVE
                ],
                team_ids=[
                    t.id for t in context.organization.teams if t.status == TeamStatus.ACTIVE
                ],
            )
        return get_active_resource_ids(organization_id=context.organization.id)

    @cached_property
    def accessible_team_ids(self) -> frozenset[int]:
        return frozenset(self._resource_ids.team_ids)

    @cached_property
    def accessible_project_ids(self) -> frozenset[int]:
        return frozenset(self._resource_ids.project_ids)


class OrganizationGlobalMembership(OrganizationGlobalAccess):
    """Access to all an organization's teams and projects with simulated membership."""

    @property
    def team_ids_with_membership(self) -> frozenset[int]:
        return self.accessible_team_ids

    @property
    def project_ids_with_team_membership(self) -> frozenset[int]:
        return self.accessible_project_ids

    def has_team_membership(self, team: Team) -> bool:
        return self.has_team_access(team)

    def has_project_membership(self, project: Project) -> bool:
        return self.has_project_access(project)


class ApiOrganizationGlobalMembership(ApiBackedOrganizationGlobalAccess):
    """Access to all an organization's teams and projects with simulated membership."""

    @property
    def is_integration_token(self) -> bool:
        return True

    @property
    def team_ids_with_membership(self) -> frozenset[int]:
        return self.accessible_team_ids

    @property
    def project_ids_with_team_membership(self) -> frozenset[int]:
        return self.accessible_project_ids

    def has_team_membership(self, team: Team) -> bool:
        return self.has_team_access(team)

    def has_project_membership(self, project: Project) -> bool:
        return self.has_project_access(project)


class DemoOrganizationViewerAccess(ApiBackedOrganizationGlobalAccess):
    """Read-only access for a signed-in non-member viewing a demo organization.

    Membership is simulated so "my projects" queries cover the whole demo
    organization, since the viewer belongs to none of its teams.
    """

    @property
    def team_ids_with_membership(self) -> frozenset[int]:
        return self.accessible_team_ids

    @property
    def project_ids_with_team_membership(self) -> frozenset[int]:
        return self.accessible_project_ids

    def has_team_membership(self, team: Team) -> bool:
        return self.has_team_access(team)

    def has_project_membership(self, project: Project) -> bool:
        return self.has_project_access(project)


@dataclass
class OrganizationlessAccess(Access):
    auth_state: RpcAuthState

    @cached_property
    def permissions(self) -> frozenset[str]:
        return frozenset(self.auth_state.permissions)

    def has_team_access(self, team: Team) -> bool:
        return False

    def has_project_access(self, project: Project) -> bool:
        return False

    @property
    def sso_is_valid(self) -> bool:
        return self.auth_state.sso_state.is_valid

    @property
    def requires_sso(self) -> bool:
        return self.auth_state.sso_state.is_required

    @property
    def can_skip_sso(self) -> bool:
        return self.auth_state.sso_state.can_skip

    @property
    def has_open_membership(self) -> bool:
        return False

    @property
    def has_global_access(self) -> bool:
        return False

    @property
    def scopes(self) -> frozenset[str]:
        return frozenset()

    # TODO(cathy): remove this
    @property
    def role(self) -> str | None:
        return None

    def has_role_in_organization(
        self, role: str, organization: Organization, user_id: int | None
    ) -> bool:
        if user_id:
            return has_role_in_organization(role=role, organization=organization, user_id=user_id)
        return False

    @property
    def team_ids_with_membership(self) -> frozenset[int]:
        return frozenset()

    @property
    def accessible_team_ids(self) -> frozenset[int]:
        return frozenset()

    @property
    def project_ids_with_team_membership(self) -> frozenset[int]:
        return frozenset()

    @property
    def accessible_project_ids(self) -> frozenset[int]:
        return frozenset()

    def has_team_scope(self, team: Team, scope: str) -> bool:
        check_scope_declaration(scope)
        return False

    def get_team_role(self, team: Team) -> TeamRole | None:
        return None

    def has_any_project_scope(self, project: Project, scopes: Collection[str]) -> bool:
        check_scope_declarations(scopes)
        if not self.has_project_access(project):
            return False

        return any(self.has_scope(scope) for scope in scopes)


class SystemAccess(OrganizationlessAccess):
    def __init__(self) -> None:
        super().__init__(
            auth_state=RpcAuthState(
                sso_state=RpcMemberSsoState(is_required=False, is_valid=False),
                permissions=[],
            ),
        )

    @property
    def has_global_access(self) -> bool:
        return True

    def has_permission(self, permission: str) -> bool:
        return True

    def has_scope(self, scope: str) -> bool:
        check_scope_declaration(scope)
        return True

    def has_team_access(self, team: Team) -> bool:
        return True

    def has_project_access(self, project: Project) -> bool:
        return True

    # The semantically correct behavior for accessible_(team|project)_ids would be to
    # query for all teams or projects in the system, which we don't want to attempt.
    # Code paths that may have SystemAccess must avoid looking at these properties.
    @property
    def accessible_team_ids(self) -> frozenset[int]:
        return frozenset()

    @property
    def accessible_project_ids(self) -> frozenset[int]:
        return frozenset()


class NoAccess(OrganizationlessAccess):
    def __init__(self) -> None:
        super().__init__(
            auth_state=RpcAuthState(
                sso_state=RpcMemberSsoState(is_required=False, is_valid=True),
                permissions=[],
            ),
        )


def _propagate_superuser_access(
    request: _HttpRequestWithUser,
    org_context: RpcUserOrganizationContext,
    su: Superuser | None,
) -> None:
    # Members use their normal callback permissions and user flags; adding this
    # claim would instead force read-only access and a five-minute VC lifetime.
    if org_context.member is not None:
        return
    if request.auth is not None or su is None or not su.is_active:
        return
    if su.requires_org_auth(org_context.organization):
        return
    expires_at = get_superuser_access_expiry(su, org_context.organization.id)
    if expires_at is not None:
        set_viewer_context_superuser(
            user_id=request.user.id,
            organization_id=org_context.organization.id,
            superuser=SuperuserAccess(expires_at=expires_at),
        )


def from_request_org_and_scopes(
    *,
    request: HttpRequest,
    rpc_user_org_context: RpcUserOrganizationContext | None = None,
    scopes: Iterable[str] | None = None,
) -> Access:
    """
    Note that `scopes` is usually None because request.auth is not set at `get_authorization_header`
    when the request is made from the frontend using cookies
    """
    if isinstance(request.auth, AuthenticatedToken) and request.auth.superuser is not None:
        if rpc_user_org_context is None:
            return DEFAULT
        return from_superuser_access(request.auth, rpc_user_org_context)
    if is_agent_auth(request.auth):
        if rpc_user_org_context is None:
            return DEFAULT
        return from_agent_auth(request.auth, rpc_user_org_context)

    is_staff = is_active_staff(request)

    if not rpc_user_org_context:
        return from_user_and_rpc_user_org_context(
            user=request.user,
            rpc_user_org_context=rpc_user_org_context,
            is_superuser=is_active_superuser(request),
            is_staff=is_staff,
            scopes=scopes,
        )

    if getattr(request, "actual_user", None) is not None:
        if not should_allow_superuser_access(rpc_user_org_context):
            raise DataSecrecyError()

    if getattr(request.user, "is_sentry_app", False):
        return _from_rpc_sentry_app(rpc_user_org_context)

    if is_active_superuser(request):
        su = getattr(request, "superuser", None)
        if su is None and request.auth is None:
            su = Superuser(request)
        requires_org_auth = su is not None and su.requires_org_auth(
            rpc_user_org_context.organization
        )
        if requires_org_auth and rpc_user_org_context.member is None:
            setattr(request, "_superuser_needs_org_auth", rpc_user_org_context.organization.slug)

        member = rpc_user_org_context.member
        auth_state = access_service.get_user_auth_state(
            user_id=request.user.id,
            organization_id=rpc_user_org_context.organization.id,
            is_superuser=True,
            is_staff=is_staff,
            org_member=member,
        )

        superuser_scopes = get_superuser_scopes(auth_state, rpc_user_org_context)
        if scopes:
            superuser_scopes = superuser_scopes.union(set(scopes))
        if member and member.scopes:
            superuser_scopes = superuser_scopes.union(set(member.scopes))

        _propagate_superuser_access(request, rpc_user_org_context, su)

        return ApiBackedOrganizationGlobalAccess(
            rpc_user_organization_context=rpc_user_org_context,
            auth_state=auth_state,
            scopes=superuser_scopes,
        )

    if request.auth is not None and not has_user(request.user):
        return from_rpc_auth(request.auth, rpc_user_org_context)

    if is_demo_organization_viewer(request, rpc_user_org_context):
        return DemoOrganizationViewerAccess(
            rpc_user_organization_context=rpc_user_org_context,
            auth_state=access_service.get_user_auth_state(
                user_id=request.user.id,
                organization_id=rpc_user_org_context.organization.id,
                is_superuser=False,
                is_staff=is_staff,
                org_member=None,
            ),
            scopes=get_readonly_scopes(),
        )

    return from_user_and_rpc_user_org_context(
        user=request.user,
        rpc_user_org_context=rpc_user_org_context,
        is_superuser=False,
        is_staff=is_staff,
        scopes=scopes,
    )


def is_demo_organization_viewer(
    request: HttpRequest, rpc_user_org_context: RpcUserOrganizationContext
) -> bool:
    """A signed-in user browsing a demo organization they don't belong to."""
    return (
        request.auth is None
        and rpc_user_org_context.member is None
        and normalize_valid_user(request.user) is not None
        and is_demo_mode_enabled()
        and is_demo_org(rpc_user_org_context.organization)
    )


def organizationless_access(
    user: User | RpcUser | AnonymousUser, is_superuser: bool, is_staff: bool
) -> Access:
    return OrganizationlessAccess(
        auth_state=access_service.get_user_auth_state(
            user_id=user.id,
            is_superuser=is_superuser,
            is_staff=is_staff,
            organization_id=None,
            org_member=None,
        )
    )


def normalize_valid_user(
    user: User | RpcUser | AnonymousUser | ServiceAccountPrincipal | None,
) -> User | RpcUser | None:
    if not user or not has_user(user) or not user.is_active:
        return None
    return user


def from_user_and_rpc_user_org_context(
    *,
    user: User | AnonymousUser | RpcUser | None,
    rpc_user_org_context: RpcUserOrganizationContext | None = None,
    is_superuser: bool = False,
    is_staff: bool = False,
    scopes: Iterable[str] | None = None,
    auth_state: RpcAuthState | None = None,
) -> Access:
    if (user := normalize_valid_user(user)) is None:
        return DEFAULT

    if not rpc_user_org_context or not rpc_user_org_context.member:
        return organizationless_access(user, is_superuser, is_staff)

    return from_rpc_member(
        rpc_user_organization_context=rpc_user_org_context,
        scopes=scopes,
        is_superuser=is_superuser,
        is_staff=is_staff,
        auth_state=auth_state,
    )


def from_request(
    request: Request, organization: Organization | None = None, scopes: Iterable[str] | None = None
) -> Access:
    if isinstance(request.auth, AuthenticatedToken) and (
        is_agent_auth(request.auth) or request.auth.superuser is not None
    ):
        if organization is None:
            return DEFAULT
        return from_auth(request.auth, organization)

    is_staff = is_active_staff(request)

    if not organization:
        return from_user(
            request.user,
            organization=organization,
            scopes=scopes,
            is_superuser=is_active_superuser(request),
            is_staff=is_staff,
        )

    if getattr(request, "actual_user", None) is not None:
        if not should_allow_superuser_access(organization):
            raise DataSecrecyError()

    if request.user.is_authenticated and request.user.is_sentry_app:
        return _from_sentry_app(require_user(request), organization=organization)

    if is_active_superuser(request):
        member: OrganizationMember | None = None
        try:
            member = OrganizationMember.objects.get(
                user_id=request.user.id, organization_id=organization.id
            )
        except OrganizationMember.DoesNotExist:
            pass
        auth_state = access_service.get_user_auth_state(
            user_id=request.user.id,
            organization_id=organization.id,
            is_superuser=True,
            is_staff=is_staff,
            org_member=(summarize_member(member) if member is not None else None),
        )
        sso_state = auth_state.sso_state

        superuser_scopes = get_superuser_scopes(auth_state, organization)
        if scopes:
            superuser_scopes = superuser_scopes.union(set(scopes))
        if member and (member_scopes := member.get_scopes()):
            superuser_scopes = superuser_scopes.union(set(member_scopes))

        return OrganizationGlobalAccess(
            organization=organization,
            _member=member,
            scopes=superuser_scopes,
            sso_is_valid=sso_state.is_valid,
            requires_sso=sso_state.is_required,
            can_skip_sso=sso_state.can_skip,
            permissions=access_service.get_permissions_for_user(request.user.id),
        )

    if request.auth is not None and not has_user(request.user):
        return from_auth(request.auth, organization)

    return from_user(user=request.user, organization=organization, scopes=scopes, is_staff=is_staff)


def _roleless_scopes(scopes: Iterable[str], organization_id: int) -> frozenset[str]:
    """
    The scopes that a caller with no role, such as a service account or Sentry App, can
    use. The attachments role filters members' attachment scopes, so a caller with no
    role holds them only where every member does.
    """
    scopes = frozenset(scopes)
    if scopes & ATTACHMENT_SCOPES and not role_meets_attachments_role(
        None,
        organization_service.get_option(
            organization_id=organization_id, key="sentry:attachments_role"
        ),
    ):
        return scopes - ATTACHMENT_SCOPES
    return scopes


def _sentry_app_scopes(
    scope_list: Iterable[str], organization: Organization | RpcOrganization
) -> frozenset[str]:
    granted = frozenset(scope_list)
    # Sentry App scopes aren't capped by member role scopes, so add granular
    # scopes only where the organization's roles grant them too.
    if features.has("organizations:granular-permission-scopes", organization):
        # project:read never let a Sentry App read attachments, so only an explicit grant
        # gives it attachment:read.
        granted = translate_deprecated_scopes(granted) - ({"attachment:read"} - granted)
    # Sentry Apps could never delete attachments.
    return _roleless_scopes(granted - {"attachment:write"}, organization.id)


# only used internally
def _from_sentry_app(user: User, organization: Organization | None = None) -> Access:
    if not organization:
        return NoAccess()

    sentry_app_query = SentryApp.objects.filter(proxy_user=user)

    if not sentry_app_query.exists():
        return NoAccess()

    sentry_app = sentry_app_query.get()

    if not sentry_app.is_installed_on(organization):
        return NoAccess()

    return OrganizationGlobalMembership(
        organization, _sentry_app_scopes(sentry_app.scope_list, organization), sso_is_valid=True
    )


def _from_rpc_sentry_app(context: RpcUserOrganizationContext | None = None) -> Access:
    from sentry.sentry_apps.services.app import app_service

    if not context or context.user_id is None:
        return NoAccess()

    installation = app_service.find_installation_by_proxy_user(
        proxy_user_id=context.user_id, organization_id=context.organization.id
    )
    if installation is None:
        return NoAccess()

    return ApiOrganizationGlobalMembership(
        rpc_user_organization_context=context,
        auth_state=RpcAuthState(
            sso_state=RpcMemberSsoState(
                is_valid=True,
                is_required=False,
            ),
            permissions=[],
        ),
        scopes=_sentry_app_scopes(installation.sentry_app.scope_list, context.organization),
    )


def from_user(
    user: User | RpcUser | AnonymousUser | ServiceAccountPrincipal | None,
    organization: Organization | None = None,
    scopes: Iterable[str] | None = None,
    is_superuser: bool = False,
    is_staff: bool = False,
) -> Access:
    if (user := normalize_valid_user(user)) is None:
        return DEFAULT

    if not organization:
        return organizationless_access(user, is_superuser, is_staff)

    try:
        om = OrganizationMember.objects.get(user_id=user.id, organization_id=organization.id)
    except OrganizationMember.DoesNotExist:
        return organizationless_access(user, is_superuser, is_staff)

    # ensure cached relation
    om.organization = organization

    return from_member(om, scopes=scopes, is_superuser=is_superuser, is_staff=is_staff)


def from_member(
    member: OrganizationMember,
    scopes: Iterable[str] | None = None,
    is_superuser: bool = False,
    is_staff: bool = False,
) -> Access:
    scope_intersection = _intersect_member_and_token_scopes(member.get_scopes(), scopes)

    if (is_superuser or is_staff) and member.user_id is not None:
        # "permissions" is a bit of a misnomer -- these are all admin level permissions, and the intent is that if you
        # have them, you can only use them when you are acting, as a superuser or staff. This is intentional.
        permissions = access_service.get_permissions_for_user(member.user_id)
    else:
        permissions = frozenset()

    return OrganizationMemberAccess(member, scope_intersection, permissions, scopes)


def from_rpc_member(
    rpc_user_organization_context: RpcUserOrganizationContext,
    scopes: Iterable[str] | None = None,
    is_superuser: bool = False,
    is_staff: bool = False,
    auth_state: RpcAuthState | None = None,
) -> Access:
    if rpc_user_organization_context.user_id is None:
        return DEFAULT

    return RpcBackedAccess(
        rpc_user_organization_context=rpc_user_organization_context,
        scopes_upper_bound=_wrap_scopes(scopes),
        auth_state=auth_state
        or access_service.get_user_auth_state(
            user_id=rpc_user_organization_context.user_id,
            organization_id=rpc_user_organization_context.organization.id,
            is_superuser=is_superuser,
            is_staff=is_staff,
            org_member=rpc_user_organization_context.member,
        ),
    )


# Org auth tokens and organization API keys have no role, and never reached attachments.
ORG_TOKEN_SCOPES = frozenset(settings.SENTRY_SCOPES) - ATTACHMENT_SCOPES


def from_auth(auth: AuthenticatedToken, organization: Organization) -> Access:
    if isinstance(auth, AuthenticatedToken) and auth.superuser is not None:
        context = organization_service.get_access_context(
            organization_id=organization.id,
            user_id=auth.user_id,
        )
        return from_superuser_access(auth, context) if context is not None else DEFAULT
    if is_system_auth(auth):
        return SystemAccess()
    if is_service_account_auth(auth):
        return from_service_account_auth(auth, organization.id)
    if is_agent_auth(auth):
        access: Access = DEFAULT
        if auth.user_id is not None and auth.organization_id == organization.id:
            try:
                member = OrganizationMember.objects.get(
                    user_id=auth.user_id, organization_id=organization.id
                )
            except OrganizationMember.DoesNotExist:
                pass
            else:
                member.organization = organization
                access = from_member(member, scopes=auth.get_scopes())
        return access
    auth_organization_id = auth.organization_id
    if auth_organization_id is not None and auth_organization_id == organization.id:
        return OrganizationGlobalAccess(auth_organization_id, ORG_TOKEN_SCOPES, sso_is_valid=True)
    else:
        return DEFAULT


def from_rpc_auth(
    auth: AuthenticatedToken, rpc_user_org_context: RpcUserOrganizationContext
) -> Access:
    if isinstance(auth, AuthenticatedToken) and auth.superuser is not None:
        return from_superuser_access(auth, rpc_user_org_context)
    if is_system_auth(auth):
        return SystemAccess()
    if is_service_account_auth(auth):
        return from_service_account_auth(auth, rpc_user_org_context.organization.id)
    if is_agent_auth(auth):
        # Agents are non-user actors with member-derived, capped authority -- never the
        # org-global access an org token gets. Dispatched here so the cap holds at the
        # shared userless-auth choke, not only in determine_access.
        return from_agent_auth(auth, rpc_user_org_context)
    if auth.organization_id == rpc_user_org_context.organization.id:
        return ApiBackedOrganizationGlobalAccess(
            rpc_user_organization_context=rpc_user_org_context,
            auth_state=RpcAuthState(
                permissions=[],
                sso_state=RpcMemberSsoState(
                    is_valid=True,
                    is_required=False,
                ),
            ),
            scopes=ORG_TOKEN_SCOPES,
        )
    else:
        return DEFAULT


def from_agent_auth(
    auth: AuthenticatedToken, rpc_user_org_context: RpcUserOrganizationContext
) -> Access:
    """Access for a Seer agent capability token: a non-user actor acting on behalf of a
    member. Unlike an org token, the agent is not org-global — its authority is the
    delegating member's, capped by the token's scopes, so project access follows the
    member's teams. The context MUST be resolved for the delegating user_id."""
    # Bound to the org it was minted for; never honored elsewhere, even if the
    # delegating user is also a member of the requested org.
    if auth.organization_id != rpc_user_org_context.organization.id:
        return DEFAULT
    if auth.user_id != rpc_user_org_context.user_id:
        return DEFAULT
    # No membership (never a member, or revoked since mint) -> no access. Required
    # explicitly because RpcBackedAccess would otherwise hand back the full token
    # scopes uncapped when member is None.
    if rpc_user_org_context.member is None:
        return DEFAULT
    return from_rpc_member(rpc_user_org_context, scopes=auth.get_scopes())


def from_service_account_auth(auth: AuthenticatedToken, organization_id: int) -> Access:
    # Bound to the account's own org, like agent tokens.
    if auth.entity_id is None or auth.organization_id != organization_id:
        return DEFAULT
    # The token doesn't carry `all_projects`, so read it from a replica of the account:
    # a read replica on control, the cell replica elsewhere. An account deactivated since
    # authentication gets no access.
    if SiloMode.get_current_mode() == SiloMode.CONTROL:
        all_projects = (
            ServiceAccount.objects.using_replica()
            .filter(id=auth.entity_id, organization_id=organization_id, is_active=True)
            .values_list("all_projects", flat=True)
            .first()
        )
    else:
        all_projects = (
            ServiceAccountReplica.objects.filter(
                service_account_id=auth.entity_id, organization_id=organization_id, is_active=True
            )
            .values_list("all_projects", flat=True)
            .get_or_none()
        )
    if all_projects is None:
        return DEFAULT
    return ServiceAccountAccess(
        service_account_id=auth.entity_id,
        organization_id=organization_id,
        scopes=_roleless_scopes(auth.get_scopes(), organization_id),
        all_projects=all_projects,
    )


def from_superuser_access(
    auth: AuthenticatedToken, rpc_user_org_context: RpcUserOrganizationContext
) -> Access:
    if (
        auth.superuser is None
        or auth.organization_id != rpc_user_org_context.organization.id
        or auth.user_id != rpc_user_org_context.user_id
    ):
        return DEFAULT
    users = user_service.get_many(filter={"user_ids": [auth.user_id]})
    user = users[0] if users else None
    if user is None:
        return DEFAULT
    delegated = resolve_superuser_access(auth.superuser, user, rpc_user_org_context)
    if delegated is None:
        return DEFAULT
    scopes, _ = delegated
    return ApiBackedOrganizationGlobalAccess(
        rpc_user_organization_context=rpc_user_org_context,
        auth_state=RpcAuthState(
            sso_state=RpcMemberSsoState(is_valid=True, is_required=False), permissions=[]
        ),
        scopes=scopes & set(auth.get_scopes()),
    )


DEFAULT = NoAccess()
