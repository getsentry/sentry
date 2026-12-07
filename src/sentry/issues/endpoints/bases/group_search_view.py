from rest_framework.request import Request
from rest_framework.views import APIView

from sentry.api.bases.organization import OrganizationPermission
from sentry.auth.principal import is_acting_user
from sentry.auth.superuser import is_active_superuser
from sentry.models.groupsearchview import GroupSearchView
from sentry.models.organization import Organization


class GroupSearchViewPermission(OrganizationPermission):
    # Only non-public endpoints use this, so it accepts only the saved_query scopes.
    # Tokens holding org:read still get in through deprecated scope translation.
    scope_map = {
        "GET": ["saved_query:read"],
        "POST": ["saved_query:write"],
        "PUT": ["saved_query:write"],
        "DELETE": ["saved_query:write"],
    }

    # No deprecated scopes are listed, so this is a no-op. It keeps the class covered
    # by the opted-in permission tests in tests/sentry/api/bases/test_organization.py.
    rejects_deprecated_scopes = True

    def has_object_permission(self, request: Request, view: APIView, obj: object) -> bool:
        if isinstance(obj, Organization):
            return super().has_object_permission(request, view, obj)

        if isinstance(obj, GroupSearchView):
            # Org members can view or create any GroupSearchView
            if request.method == "GET" or request.method == "POST":
                return True

            # The creator can edit their own GroupSearchView
            # Org owners/managers and superusers may edit any GroupSearchView
            if (
                is_acting_user(request.user, obj.user_id)
                or request.access.has_scope("org:write")
                or is_active_superuser(request)
            ):
                return True

            return False

        return False
