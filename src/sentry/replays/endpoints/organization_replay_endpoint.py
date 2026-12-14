from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.models.organization import Organization
from sentry.replays.permissions import has_replay_permission


class OrganizationReplayPermission(OrganizationPermission):
    scope_map = {
        "GET": ["org:read", "org:write", "org:admin", "replay:read"],
    }


class OrganizationReplayEndpoint(OrganizationEndpoint):
    """
    Base endpoint for replay-related organization endpoints.
    Provides centralized feature and permission checks for session replay access.
    Added to ensure that all replay endpoints are consistent and follow the same pattern
    for allowing granular user-based replay access control, in addition to the existing
    role-based access control and feature flag-based access control.
    """

    owner = ApiOwner.DATA_BROWSING
    permission_classes: tuple[type[BasePermission], ...] = (OrganizationReplayPermission,)

    def check_replay_access(self, request: Request, organization: Organization) -> None:
        """
        Check if the session replay feature is enabled and user has replay permissions.
        Raises NotFound if feature is disabled, PermissionDenied if user lacks access.
        """
        if not features.has("organizations:session-replay", organization, actor=request.user):
            raise NotFound()

        if not has_replay_permission(request, organization):
            raise PermissionDenied()
