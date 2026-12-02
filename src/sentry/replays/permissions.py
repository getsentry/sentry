from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.http import HttpRequest

from sentry.auth.principal import is_owned_by_acting_user
from sentry.auth.superuser import superuser_has_permission
from sentry.models.apiscopes import ApiScopes
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.organizationmember import OrganizationMember
from sentry.models.orgauthtoken import is_org_auth_token_auth
from sentry.models.team import TeamStatus
from sentry.replays.models import OrganizationMemberReplayAccess, TeamReplayAccess
from sentry.sentry_apps.services.app import app_service

if TYPE_CHECKING:
    from sentry.models.organization import Organization

REPLAY_SCOPES = frozenset(ApiScopes.replay)


def has_replay_permission(request: HttpRequest, organization: Organization) -> bool:
    """
    Determine whether a user has permission to access replay data for a given organization.

    Rules:
    - Superusers always have access.
    - Org auth tokens with event:read scope have access (replays are event data).
    - SentryApp proxy users with event:read scope have access (replays are event data).
    - If the 'sentry:granular-replay-permissions' org option is not set or falsy, all org members have access.
    - Otherwise, only members on the OrganizationMemberReplayAccess allowlist, or active members
      of an IdP-provisioned team in TeamReplayAccess, have access. If neither has records, no one
      has access.
    - Returns True if allowed, False otherwise.
    """
    if superuser_has_permission(request):
        return True

    # Allow access if feature is turned off for org
    if granular_permissions_turned_off(organization):
        return True
    # Allow API access with org tokens
    auth = getattr(request, "auth", None)
    if is_org_auth_token_auth(auth) and auth.has_scope("event:read"):
        return True
    # Allow access to SentryApp with proxy user
    if is_sentry_app_with_permission(request.user, organization):
        return True

    # Decline access if user is not an org member
    member = get_org_member(organization, request)
    if not member:
        return False

    if OrganizationMemberReplayAccess.objects.filter(organizationmember=member).exists():
        return True

    # Only IdP-provisioned teams count: their membership can't be changed through open
    # membership or team access requests, so the IdP stays the source of truth.
    return TeamReplayAccess.objects.filter(
        team__organization_id=organization.id,
        team__status=TeamStatus.ACTIVE,
        team__idp_provisioned=True,
        team__organizationmemberteam__organizationmember=member,
        team__organizationmemberteam__is_active=True,
    ).exists()


def member_has_replay_access(member: OrganizationMember) -> bool:
    """
    Whether the organization's replay permissions let the member see replays. When granular
    replay permissions are on, only members on the allowlist can; an empty allowlist means no one.
    """
    if not member.organization.get_option("sentry:granular-replay-permissions"):
        return True
    return OrganizationMemberReplayAccess.objects.filter(organizationmember_id=member.id).exists()


def is_sentry_app_with_permission(user: Any, organization: Organization) -> bool:
    """Check if user is a SentryApp proxy user with event:read scope."""
    # SentryApp proxy users get access based on their scopes, not member allowlist.
    # Replays are event data, so event:read scope grants replay access.
    if not getattr(user, "is_sentry_app", False):
        return False
    installation = app_service.find_installation_by_proxy_user(
        proxy_user_id=user.id, organization_id=organization.id
    )
    if installation is None:
        return False
    return "event:read" in installation.sentry_app.scope_list


def granular_permissions_turned_off(organization: Organization) -> bool:
    """Check if granular replay permissions are disabled for the organization."""
    org_option = OrganizationOption.objects.get_or_none(
        organization=organization, key="sentry:granular-replay-permissions"
    )
    return not org_option or not org_option.value


def get_org_member(organization: Organization, request: HttpRequest) -> OrganizationMember | None:
    """Get the OrganizationMember for the request user, or None if not a member."""
    try:
        return OrganizationMember.objects.get(
            is_owned_by_acting_user(request.user), organization=organization
        )
    except OrganizationMember.DoesNotExist:
        return None
