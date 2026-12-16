from typing import Any

from drf_spectacular.utils import OpenApiParameter
from rest_framework.request import Request
from rest_framework.views import APIView

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.api.exceptions import ResourceDoesNotExist, UserRequired
from sentry.apidocs.parameters import CursorQueryParam
from sentry.auth.principal import has_user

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
