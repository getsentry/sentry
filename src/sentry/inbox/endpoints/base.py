from typing import Any

from django.db.models import BigIntegerField, Case, Exists, OuterRef, Q, QuerySet, When
from django.db.models.functions import Cast
from drf_spectacular.utils import OpenApiParameter
from rest_framework.request import Request
from rest_framework.views import APIView

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.api.exceptions import ResourceDoesNotExist, UserRequired
from sentry.apidocs.parameters import CursorQueryParam
from sentry.auth.principal import has_user, require_user
from sentry.constants import ObjectStatus
from sentry.inbox.issue import ISSUE
from sentry.inbox.notebook import NOTEBOOK
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.notebooks.access import has_notebooks_access
from sentry.notebooks.models import Notebook
from sentry.notifications.models.inboxitem import InboxItem

PAGINATION_PARAMETERS = [
    CursorQueryParam,
    OpenApiParameter(
        "per_page", int, description="Results per page, from 1 to 100. Defaults to 25."
    ),
]


class OrganizationInboxPermission(OrganizationPermission):
    scope_map = {
        "GET": ["inbox:read"],
        "PUT": ["inbox:write"],
        "DELETE": ["inbox:write"],
    }

    def has_permission(self, request: Request, view: APIView) -> bool:
        if (request.auth is not None or request.user.is_authenticated) and not has_user(
            request.user
        ):
            raise UserRequired()
        return super().has_permission(request, view)


class OrganizationInboxEndpoint(OrganizationEndpoint):
    owner = ApiOwner.ISSUES
    requires_user = True
    permission_classes = (OrganizationInboxPermission,)

    def convert_args(
        self, request: Request, *args: Any, **kwargs: Any
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        args, kwargs = super().convert_args(request, *args, **kwargs)
        if not features.has(
            "organizations:universal-inbox", kwargs["organization"], actor=request.user
        ):
            raise ResourceDoesNotExist
        return args, kwargs

    def get_visible_items(
        self, request: Request, organization: Organization
    ) -> QuerySet[InboxItem]:
        items = InboxItem.objects.filter(
            organization=organization, user_id=require_user(request).id, status=ObjectStatus.ACTIVE
        )
        # Issue and notebook recorders store their bigint primary keys as strings.
        items = items.alias(
            subject_pk=Case(
                When(
                    subject_type__in=(ISSUE.subject_type, NOTEBOOK.subject_type),
                    then=Cast("subject_id", BigIntegerField()),
                )
            )
        )

        issues = Group.objects.filter(
            pk=OuterRef("subject_pk"),
            project__organization=organization,
            project__status=ObjectStatus.ACTIVE,
        )
        if not request.access.has_global_access:
            issues = issues.filter(project_id__in=request.access.accessible_project_ids)
        visible = Q(Exists(issues), subject_type=ISSUE.subject_type)

        if has_notebooks_access(organization, actor=request.user):
            notebooks = Notebook.objects.filter(
                pk=OuterRef("subject_pk"), organization=organization
            )
            visible |= Q(Exists(notebooks), subject_type=NOTEBOOK.subject_type)

        return items.filter(visible)
