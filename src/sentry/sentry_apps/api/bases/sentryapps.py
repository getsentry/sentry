from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any, cast

import sentry_sdk
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from sentry_sdk import Scope

from sentry import options
from sentry.api.authentication import ClientIdSecretAuthentication, JWTClientSecretAuthentication
from sentry.api.base import Endpoint
from sentry.api.exceptions import SsoRequired
from sentry.api.permissions import SentryPermission, StaffPermissionMixin
from sentry.auth import access
from sentry.auth.principal import acting_user_id, is_acting_user, require_user
from sentry.auth.scope_declaration import update_permission_scope_declaration
from sentry.auth.staff import is_active_staff
from sentry.auth.superuser import is_active_superuser, superuser_has_permission
from sentry.integrations.api.bases.integration import PARANOID_GET
from sentry.models.organization import OrganizationStatus
from sentry.organizations.services.organization import (
    RpcOrganization,
    RpcUserOrganizationContext,
    organization_service,
)
from sentry.sentry_apps.models.sentry_app import SentryApp
from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation
from sentry.sentry_apps.services.app import RpcSentryApp, RpcSentryAppInstallation, app_service
from sentry.sentry_apps.services.cell.model import RpcSentryAppError
from sentry.sentry_apps.utils.errors import (
    SentryAppError,
    SentryAppIntegratorError,
    SentryAppPublicErrorBody,
    SentryAppSentryError,
)
from sentry.service_accounts.auth import is_service_account_auth
from sentry.users.models.user import User
from sentry.users.services.user import RpcUser
from sentry.users.services.user.service import user_service
from sentry.utils.strings import to_single_line_str

COMPONENT_TYPES = ["stacktrace-link", "issue-link"]

logger = logging.getLogger(__name__)


def ensure_scoped_permission(request: Request, allowed_scopes: Sequence[str] | None) -> bool:
    """
    Verifies the User making the request has at least one required scope for
    the endpoint being requested.

    If no scopes were specified in a ``scope_map``, it means the endpoint should
    not be accessible. That is, this function expects every accessible endpoint
    to have a list of scopes.

    That list of scopes may be empty, implying that the User does not need any
    specific scope and the endpoint is public.
    """
    # If no scopes were found at all, the endpoint should not be accessible.
    if allowed_scopes is None:
        return False

    # If there are no scopes listed, it implies a public endpoint.
    if len(allowed_scopes) == 0:
        return True

    return any(request.access.has_scope(s) for s in set(allowed_scopes))


def meets_sso_requirement(request: Request, organization: RpcUserOrganizationContext) -> bool:
    """
    Whether the request may act as a member of the organization under its SSO rules.
    Leaves ``request.access`` unchanged, so it can check organizations other than the
    one the request is for.
    """
    original_access = request.access
    try:
        SentryPermission().determine_access(request, organization)
    except SsoRequired:
        return False
    finally:
        request.access = original_access
    return True


class SentryAppsPermission(SentryPermission):
    scope_map = {
        "GET": (*PARANOID_GET, "sentry_app:read"),
        "POST": ("org:write", "org:admin", "sentry_app:write"),
    }

    def has_object_permission(
        self, request: Request, view: APIView, context: RpcUserOrganizationContext
    ) -> bool:
        if not hasattr(request, "user") or not request.user:
            return False

        self.determine_access(request, context)

        if superuser_has_permission(request):
            return True

        # User must be a part of the Org they're trying to create the app in.
        if context.organization.status != OrganizationStatus.ACTIVE or not context.member:
            raise SentryAppError(
                message="User must be a part of the Org they're trying to create the app in",
                status_code=401,
            )

        assert request.method, "method must be present in request to get permissions"
        return ensure_scoped_permission(request, self.scope_map.get(request.method))


class SentryAppsAndStaffPermission(StaffPermissionMixin, SentryAppsPermission):
    """Allows staff to access the GET method of sentry apps endpoints."""

    staff_allowed_methods = {"GET"}


def _check_sentry_app_disabled(
    endpoint: IntegrationPlatformEndpoint,
    request: Request,
    sentry_app: SentryApp | RpcSentryApp,
) -> None:
    if not options.get("sentry-apps.disabled-enforcement"):
        return

    if not sentry_app.is_disabled:
        return

    if request.method in endpoint.allow_disabled_sentry_app_for_methods:
        return

    raise SentryAppError(
        message="This Sentry App has been disabled",
        status_code=403,
    )


class IntegrationPlatformEndpoint(Endpoint):
    allow_disabled_sentry_app_for_methods: set[str] = set()

    def respond_rpc_sentry_app_error(
        self, rpc_error: RpcSentryAppError
    ) -> Response[SentryAppPublicErrorBody]:
        """
        Surfaces errors from the cell-side Sentry App RPC to the client.
        """
        response_body = rpc_error.get_public_dict()
        status_code = rpc_error.status_code or 500
        response = Response(response_body, status=status_code)
        response.exception = True
        return response

    def handle_exception_with_details(
        self,
        request: Request,
        exc: Exception,
        handler_context: Mapping[str, object] | None = None,
        scope: Scope | None = None,
    ) -> Response:
        return self._handle_sentry_app_exception(
            exception=exc
        ) or super().handle_exception_with_details(request, exc, handler_context, scope)

    def _handle_sentry_app_exception(self, exception: Exception) -> Response | None:
        if isinstance(exception, (SentryAppError, SentryAppIntegratorError)):
            response_body = exception.to_public_dict()

            response = Response(response_body, status=exception.status_code)
            response.exception = True
            return response

        elif isinstance(exception, SentryAppSentryError):
            return Response(
                exception.to_public_dict(),
                status=500,
            )
        # If not an audited sentry app error then default to using default error handler
        return None


class SentryAppsBaseEndpoint(IntegrationPlatformEndpoint):
    permission_classes: tuple[type[BasePermission], ...] = (SentryAppsAndStaffPermission,)

    def _get_organization_slug(self, request: Request) -> str:
        if not isinstance(request.data, dict):
            raise SentryAppError(message="Request body must be a JSON object.")
        organization_slug = request.data.get("organization")
        if not organization_slug or not isinstance(organization_slug, str):
            error_message = "Please provide a valid value for the 'organization' field."
            raise SentryAppError(message=error_message, status_code=404)
        return organization_slug

    def _get_organization_for_superuser_or_staff(
        self, request: Request, user: RpcUser | User, organization_slug: str
    ) -> RpcUserOrganizationContext:
        context = organization_service.get_access_context_by_slug(
            slug=organization_slug,
            only_visible=False,
            user_id=user.id,
            include_resource_ids=access.should_prefetch_organization_resources(request),
        )

        if context is None:
            error_message = f"Organization '{organization_slug}' does not exist."
            raise SentryAppError(message=error_message, status_code=404)

        return context

    def _get_organization_for_user(
        self, request: Request, user: RpcUser | User, organization_slug: str
    ) -> RpcUserOrganizationContext:
        context = organization_service.get_access_context_by_slug(
            slug=organization_slug,
            only_visible=True,
            user_id=user.id,
            include_resource_ids=access.should_prefetch_organization_resources(request),
        )
        if context is None or context.member is None:
            error_message = f"User does not belong to the '{organization_slug}' organization."
            raise SentryAppError(message=to_single_line_str(error_message), status_code=403)
        return context

    def _get_org_context(self, request: Request) -> RpcUserOrganizationContext:
        organization_slug = self._get_organization_slug(request)
        user = require_user(request)

        if is_active_superuser(request) or is_active_staff(request):
            return self._get_organization_for_superuser_or_staff(request, user, organization_slug)
        else:
            return self._get_organization_for_user(request, user, organization_slug)

    def convert_args(
        self,
        request: Request,
        *args: Any,
        **kwargs: Any,
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        """
        This baseclass is the SentryApp collection endpoints:

              [GET, POST] /sentry-apps

        The GET endpoint is public and doesn't require (or handle) any query
        params or request body.

        The POST endpoint is for creating a Sentry App. Part of that creation
        is associating it with the Organization that it's created within.

        So in the case of POST requests, we want to pull the Organization out
        of the request body so that we can ensure the User making the request
        has access to it.

        Since ``convert_args`` is conventionally where you materialize model
        objects from URI params, we're applying the same logic for a param in
        the request body.
        """
        if request.method != "POST":
            return (args, kwargs)

        context = self._get_org_context(request)
        self.check_object_permissions(request, context)
        kwargs["organization"] = context.organization

        return (args, kwargs)


class SentryAppPermission(SentryPermission):
    unpublished_scope_map = {
        "GET": ("org:read", "org:integrations", "org:write", "org:admin", "sentry_app:read"),
        "PUT": ("org:write", "org:admin", "sentry_app:write"),
        "POST": ("org:admin", "sentry_app:publish"),  # used for publishing an app
        "DELETE": ("org:admin", "sentry_app:admin"),
    }

    published_scope_map = scope_map = {
        "GET": (*PARANOID_GET, "sentry_app:read"),
        "PUT": ("org:write", "org:admin", "sentry_app:write"),
        "POST": ("org:admin", "sentry_app:publish"),
        "DELETE": ("org:admin", "sentry_app:admin"),
    }

    def has_object_permission(
        self, request: Request, view: APIView, sentry_app: RpcSentryApp | SentryApp
    ) -> bool:
        scope_map = self._scopes_for_sentry_app(sentry_app)

        if not hasattr(request, "user") or not request.user:
            return False

        owner_app = access.get_organization_access_context(
            request, organization_id=sentry_app.owner_id
        )
        if owner_app is None:
            raise SentryAppError(message="Organization not found", status_code=404)

        is_public_read = sentry_app.is_published and request.method == "GET"
        try:
            self.determine_access(request, owner_app)
        except SsoRequired:
            if not is_public_read:
                raise
            # Anyone can read a published app, so a member who has not completed SSO
            # reads it the way a non-member does.
            request.access = access.DEFAULT

        if superuser_has_permission(request):
            return True

        user_id = acting_user_id(request.user)
        organizations = (
            user_service.get_organizations(user_id=user_id) if user_id is not None else ()
        )
        is_owner_service_account = (
            is_service_account_auth(request.auth)
            and request.auth.organization_id == sentry_app.owner_id
        )
        # if app is unpublished, user must be in the Org who owns the app.
        if not sentry_app.is_published and not is_owner_service_account:
            if not any(sentry_app.owner_id == org.id for org in organizations):
                raise SentryAppError(
                    message="User must be in the app owner's organization for unpublished apps",
                    status_code=403,
                    public_context={
                        "user_organizations": [org.slug for org in organizations],
                    },
                )

        # TODO(meredith): make a better way to allow for public
        # endpoints. we can't use ensure_scoped_permission now
        # that the public endpoint isn't denoted by '()'
        if is_public_read:
            return True

        return ensure_scoped_permission(request, scope_map.get(cast(str, request.method)))

    def _scopes_for_sentry_app(
        self, sentry_app: RpcSentryApp | SentryApp
    ) -> Mapping[str, Sequence[str]]:
        scope_map: Mapping[str, Sequence[str]]
        if sentry_app.is_published:
            scope_map = self.published_scope_map
        else:
            scope_map = self.unpublished_scope_map
        update_permission_scope_declaration(self, scope_map)
        return scope_map


class SentryAppAndStaffPermission(StaffPermissionMixin, SentryAppPermission):
    """Allows staff to access sentry app endpoints. Note that this is used for
    endpoints acting on a single sentry app only."""

    pass


class SentryAppBaseEndpoint(IntegrationPlatformEndpoint):
    permission_classes: tuple[type[BasePermission], ...] = (SentryAppPermission,)

    def convert_args(
        self, request: Request, sentry_app_id_or_slug: int | str, *args: Any, **kwargs: Any
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        try:
            sentry_app = SentryApp.objects.get(slug__id_or_slug=sentry_app_id_or_slug)
        except SentryApp.DoesNotExist:
            raise SentryAppError(message="Could not find the requested sentry app", status_code=404)

        self.check_object_permissions(request, sentry_app)
        _check_sentry_app_disabled(self, request, sentry_app)

        sentry_sdk.get_isolation_scope().set_tag("sentry_app", sentry_app.slug)
        sentry_sdk.get_isolation_scope().set_attribute("sentry_app", sentry_app.slug)

        kwargs["sentry_app"] = sentry_app
        return (args, kwargs)


def _is_sentry_app_installed_on_organization(request: Request, organization_id: int) -> bool:
    """Whether the caller is a Sentry App (e.g. an internal integration) installed on the org.

    Such callers authenticate as the app's proxy user, who is not an organization
    member, so membership-based checks never pass for them. Installation on the
    organization is their equivalent of membership; the access layer already
    grants them the app's scopes for organizations they are installed on.
    """
    if not getattr(request.user, "is_sentry_app", False):
        return False
    user_id = acting_user_id(request.user)
    if user_id is None:
        return False
    # convert_args and the permission class both ask; only look the installation up once.
    cache: dict[int, bool] = getattr(request, "_sentry_app_installation_cache", {})
    if organization_id not in cache:
        cache[organization_id] = (
            app_service.find_installation_by_proxy_user(
                proxy_user_id=user_id, organization_id=organization_id
            )
            is not None
        )
        request._sentry_app_installation_cache = cache  # type: ignore[attr-defined]
    return cache[organization_id]


class SentryAppInstallationsPermission(SentryPermission):
    scope_map = {
        "GET": ("org:read", "org:integrations", "org:write", "org:admin"),
        "POST": ("org:integrations", "org:write", "org:admin"),
    }

    def has_object_permission(
        self,
        request: Request,
        view: APIView,
        organization: RpcUserOrganizationContext | RpcOrganization,
    ) -> bool:
        if not hasattr(request, "user") or not request.user:
            return False

        self.determine_access(request, organization)
        if isinstance(organization, RpcUserOrganizationContext):
            organization = organization.organization

        if superuser_has_permission(request):
            return True

        # A Sentry App installed on the organization may list its installations
        # (read-only) with the scopes granted to the app, even though its proxy
        # user is not an organization member. Installing apps stays member-only.
        if getattr(request.user, "is_sentry_app", False):
            if request.method != "GET" or not _is_sentry_app_installed_on_organization(
                request, organization.id
            ):
                raise SentryAppError(
                    message="Could not find requested organization", status_code=404
                )
            return ensure_scoped_permission(request, self.scope_map.get(request.method))

        user_id = acting_user_id(request.user)
        organizations = (
            user_service.get_organizations(user_id=user_id) if user_id is not None else ()
        )
        if not any(organization.id == org.id for org in organizations):
            raise SentryAppError(
                message="User must belong to the given organization",
                status_code=403,
                public_context={"user_organizations": [org.slug for org in organizations]},
            )
        assert request.method, "method must be present in request to get permissions"
        return ensure_scoped_permission(request, self.scope_map.get(request.method))


class SentryAppInstallationsBaseEndpoint(IntegrationPlatformEndpoint):
    permission_classes = (SentryAppInstallationsPermission,)

    def convert_args(
        self,
        request: Request,
        organization_id_or_slug: int | str,
        *args: Any,
        **kwargs: Any,
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        user_id = acting_user_id(request.user)
        if str(organization_id_or_slug).isdecimal():
            context = access.get_organization_access_context(
                request, organization_id=int(organization_id_or_slug)
            )
        else:
            context = organization_service.get_access_context_by_slug(
                slug=str(organization_id_or_slug),
                only_visible=False,
                user_id=user_id,
                include_resource_ids=access.should_prefetch_organization_resources(request),
            )

        # Preserve the summary lookup's visibility rules before checking permissions.
        # Sentry Apps installed on the organization have no member row; let the
        # permission class decide for them instead of 404ing here.
        is_installed_sentry_app = (
            request.method == "GET"
            and context is not None
            and context.organization.status == OrganizationStatus.ACTIVE
            and _is_sentry_app_installed_on_organization(request, context.organization.id)
        )
        if context is None or (
            not is_active_superuser(request)
            and not is_installed_sentry_app
            and user_id is not None
            and (context.member is None or context.organization.status != OrganizationStatus.ACTIVE)
        ):
            raise SentryAppError(message="Could not find requested organization", status_code=404)
        self.check_object_permissions(request, context)

        kwargs["organization"] = context.organization
        return (args, kwargs)


class SentryAppInstallationPermission(SentryPermission):
    scope_map = {
        "GET": ("org:read", "org:integrations", "org:write", "org:admin"),
        "DELETE": ("org:integrations", "org:write", "org:admin"),
        # NOTE(mn): The only POST endpoint right now is to create External
        # Issues, which uses this baseclass since it's nested under an
        # installation.
        #
        # The scopes below really only make sense for that endpoint. Any other
        # nested endpoints will probably need different scopes - figure out how
        # to deal with that when it happens.
        "POST": ("org:integrations", "event:write", "event:admin"),
    }

    def has_permission(self, request: Request, *args: Any, **kwargs: Any) -> bool:
        # To let the app mark the installation as installed, we don't care about permissions
        if request.user.is_authenticated and request.user.is_sentry_app and request.method == "PUT":
            return True
        return super().has_permission(request, *args, **kwargs)

    def has_object_permission(
        self,
        request: Request,
        view: APIView,
        installation: RpcSentryAppInstallation | SentryAppInstallation,
    ) -> bool:
        if not hasattr(request, "user") or not request.user or not request.user.is_authenticated:
            return False

        org_context = access.get_organization_access_context(
            request, organization_id=installation.organization_id
        )
        if org_context is None:
            raise SentryAppError(message="Given organization is not valid", status_code=404)
        self.determine_access(request, org_context)

        if superuser_has_permission(request):
            return True

        # if user is an app, make sure it's for that same app
        if request.user.is_sentry_app:
            return is_acting_user(request.user, installation.sentry_app.proxy_user_id)

        # A service account has no membership; it belongs to its own organization.
        is_org_service_account = (
            is_service_account_auth(request.auth)
            and request.auth.organization_id == installation.organization_id
        )
        if (
            not (org_context.member or is_org_service_account)
            or org_context.organization.status != OrganizationStatus.ACTIVE
        ):
            raise SentryAppError(message="Given organization is not valid", status_code=404)

        assert request.method, "method must be present in request to get permissions"
        return ensure_scoped_permission(request, self.scope_map.get(request.method))


class SentryAppInstallationBaseEndpoint(IntegrationPlatformEndpoint):
    permission_classes: tuple[type[BasePermission], ...] = (SentryAppInstallationPermission,)

    def convert_args(
        self,
        request: Request,
        uuid: str,
        *args: Any,
        **kwargs: Any,
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        installations = app_service.get_many(filter={"uuids": [uuid]})
        installation = installations[0] if installations else None
        if installation is None:
            raise SentryAppError(
                message="Could not find given sentry app installation",
                status_code=404,
            )

        self.check_object_permissions(request, installation)
        _check_sentry_app_disabled(self, request, installation.sentry_app)

        sentry_sdk.get_isolation_scope().set_tag("sentry_app_installation", installation.uuid)
        sentry_sdk.get_isolation_scope().set_attribute("sentry_app_installation", installation.uuid)

        kwargs["installation"] = installation
        return (args, kwargs)


class SentryAppInstallationExternalIssuePermission(SentryAppInstallationPermission):
    scope_map = {
        "POST": ("event:write", "event:admin"),
        "DELETE": ("event:write", "event:admin"),
    }


class SentryAppInstallationExternalIssueBaseEndpoint(SentryAppInstallationBaseEndpoint):
    permission_classes = (SentryAppInstallationExternalIssuePermission,)


class SentryAppAuthorizationsPermission(SentryPermission):
    def has_object_permission(
        self,
        request: Request,
        view: APIView,
        installation: RpcSentryAppInstallation | SentryAppInstallation,
    ) -> bool:
        if not hasattr(request, "user") or not request.user:
            return False

        installation_org_context = access.get_organization_access_context(
            request, organization_id=installation.organization_id
        )
        if installation_org_context is None:
            raise SentryAppError(message="Organization not found", status_code=404)
        self.determine_access(request, installation_org_context)

        if not request.user.is_authenticated or not request.user.is_sentry_app:
            return False

        # Request must be made as the app's Proxy User, using their Client ID
        # and Secret.
        return is_acting_user(request.user, installation.sentry_app.proxy_user_id)


class SentryAppAuthorizationsBaseEndpoint(SentryAppInstallationBaseEndpoint):
    authentication_classes = (JWTClientSecretAuthentication, ClientIdSecretAuthentication)
    permission_classes = (SentryAppAuthorizationsPermission,)


class SentryInternalAppTokenPermission(SentryPermission):
    scope_map = {
        "GET": ("org:write", "org:admin", "sentry_app:write"),
        "POST": ("org:write", "org:admin", "sentry_app:write"),
        "DELETE": ("org:write", "org:admin", "sentry_app:write"),
    }

    def has_object_permission(
        self, request: Request, view: APIView, sentry_app: SentryApp | RpcSentryApp
    ) -> bool:
        if not hasattr(request, "user") or not request.user:
            return False

        owner_app = access.get_organization_access_context(
            request, organization_id=sentry_app.owner_id
        )

        if owner_app is None:
            raise SentryAppError(message="Organization not found", status_code=404)
        self.determine_access(request, owner_app)

        if superuser_has_permission(request):
            return True

        assert request.method, "method must be present in request to get permissions"
        return ensure_scoped_permission(request, self.scope_map.get(request.method))


class SentryAppStatsPermission(SentryPermission):
    scope_map = {
        "GET": ("org:read", "org:integrations", "org:write", "org:admin", "sentry_app:read"),
    }

    def has_object_permission(
        self, request: Request, view: APIView, sentry_app: SentryApp | RpcSentryApp
    ) -> bool:
        if not hasattr(request, "user") or not request.user:
            return False

        owner_app = access.get_organization_access_context(
            request, organization_id=sentry_app.owner_id
        )
        if owner_app is None:
            logger.error(
                "sentry_app_stats.permission_org_not_found",
                extra={
                    "sentry_app_id": sentry_app.id,
                    "owner_org_id": sentry_app.owner_id,
                    "user_id": acting_user_id(request.user),
                },
            )
            return False
        self.determine_access(request, owner_app)

        if is_active_superuser(request):
            return True

        assert request.method, "method must be present in request to get permissions"
        return ensure_scoped_permission(request, self.scope_map.get(request.method))


class SentryAppWebhookRequestsPermission(SentryPermission):
    scope_map = {
        "GET": ("org:write", "org:admin", "sentry_app:write"),
    }

    def has_object_permission(
        self, request: Request, view: APIView, sentry_app: SentryApp | RpcSentryApp
    ) -> bool:
        if not hasattr(request, "user") or not request.user:
            return False

        owner_app = access.get_organization_access_context(
            request, organization_id=sentry_app.owner_id
        )
        if owner_app is None:
            logger.error(
                "sentry_app_webhook_requests.permission_org_not_found",
                extra={
                    "sentry_app_id": sentry_app.id,
                    "owner_org_id": sentry_app.owner_id,
                    "user_id": acting_user_id(request.user),
                },
            )
            return False
        self.determine_access(request, owner_app)

        if is_active_superuser(request):
            return True

        assert request.method, "method must be present in request to get permissions"
        return ensure_scoped_permission(request, self.scope_map.get(request.method))
