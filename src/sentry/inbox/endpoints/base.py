from typing import Any

from django.db.models import BigIntegerField, Exists, OuterRef, Q, QuerySet
from django.db.models.functions import Cast
from drf_spectacular.utils import OpenApiParameter
from rest_framework.request import Request
from rest_framework.views import APIView

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.api.exceptions import ResourceDoesNotExist, UserRequired
from sentry.apidocs.parameters import CursorQueryParam
from sentry.auth.principal import has_user, is_owned_by_acting_user
from sentry.constants import ObjectStatus
from sentry.inbox.registry import inbox_item_type_registry
from sentry.models.organization import Organization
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
        subject_id = Cast(OuterRef("subject_id"), BigIntegerField())
        visible = Q(pk__in=[])
        for subject_type, item_type in inbox_item_type_registry.registrations.items():
            subjects = item_type.get_visible_subjects(request=request, organization=organization)
            visible |= Q(Exists(subjects.filter(pk=subject_id)), subject_type=subject_type)

        return InboxItem.objects.filter(
            is_owned_by_acting_user(request.user),
            visible,
            organization=organization,
            status=ObjectStatus.ACTIVE,
        )
