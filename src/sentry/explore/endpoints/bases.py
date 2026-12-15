from django.db.models import Exists, OuterRef, Q, QuerySet
from rest_framework.request import Request
from rest_framework.views import APIView

from sentry.api.bases.organization import OrganizationPermission
from sentry.auth.access import ServiceAccountAccess
from sentry.auth.principal import is_acting_user, is_owned_by_acting_user
from sentry.explore.models import ExploreSavedQuery, ExploreSavedQueryProject
from sentry.models.organization import Organization


class ExploreSavedQueryPermission(OrganizationPermission):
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

        if isinstance(obj, ExploreSavedQuery):
            # Prebuilt queries are product-level content with no user data; any org member
            # should be able to see and open them regardless of project access.
            if obj.prebuilt_id is not None:
                return True

            # 1. Saved Query contains certain projects
            if obj.projects.exists():
                return request.access.has_projects_access(obj.projects.all())

            # 2. Saved Query covers all projects or all my projects

            # Open membership is for people, and a service account has no projects to
            # call "mine", so only one that reaches every project can reach these.
            if isinstance(request.access, ServiceAccountAccess):
                return request.access.has_all_projects

            # allow when Open Membership
            if obj.organization.flags.allow_joinleave:
                return True

            # allow for Managers and Owners
            if request.access.has_scope("org:write"):
                return True

            # allow for creator
            if is_acting_user(request.user, obj.created_by_id):
                return True

            return False
        return True


class ExploreSavedFormulaPermission(OrganizationPermission):
    # Any organization member can read and change any formula, including ones
    # created by someone else. Only non-public endpoints use this, so it accepts only
    # the saved_query scopes.
    scope_map = {
        "GET": ["saved_query:read"],
        "POST": ["saved_query:write"],
        "PUT": ["saved_query:write"],
        "DELETE": ["saved_query:write"],
    }

    # No deprecated scopes are listed, so this is a no-op. It keeps the class covered
    # by the opted-in permission tests in tests/sentry/api/bases/test_organization.py.
    rejects_deprecated_scopes = True


def filter_to_accessible_explore_queries(
    request: Request, queryset: QuerySet[ExploreSavedQuery]
) -> QuerySet[ExploreSavedQuery]:
    """
    Filter an ``ExploreSavedQuery`` queryset to only those rows the request actor can access.

    This mirrors ``ExploreSavedQueryPermission.has_object_permission`` so that listing endpoints
    return the same set the detail endpoint would allow on a per-row basis.
    """
    access = request.access

    # A service account sees every saved query only when it reaches every project, as in
    # `has_object_permission`. Otherwise it sees only queries over its linked projects.
    if isinstance(access, ServiceAccountAccess):
        if access.has_all_projects:
            return queryset
    # Open Membership and Managers/Owners can see every saved query in the org.
    elif access.has_global_access or access.has_scope("org:write"):
        return queryset

    accessible_project_ids = access.accessible_project_ids

    # Prebuilt queries are product-level content and bypass project access in
    # `has_object_permission`; the queryset filter must do the same.
    is_prebuilt = Q(prebuilt_id__isnull=False)

    # Hide non-prebuilt queries that reference at least one project the actor can't access.
    has_inaccessible_project = ExploreSavedQueryProject.objects.filter(
        explore_saved_query_id=OuterRef("id"),
    ).exclude(project_id__in=accessible_project_ids)
    queryset = queryset.exclude(Q(Exists(has_inaccessible_project)) & ~is_prebuilt)

    # For non-prebuilt queries that target no projects ("All Projects" / "My Projects"),
    # only show those the actor created. Open Membership and org:write are already
    # short-circuited above.
    has_any_project = ExploreSavedQueryProject.objects.filter(
        explore_saved_query_id=OuterRef("id"),
    )
    queryset = queryset.filter(
        Exists(has_any_project)
        | is_owned_by_acting_user(request.user, "created_by_id")
        | is_prebuilt
    )

    return queryset
