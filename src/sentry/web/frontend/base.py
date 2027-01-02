from __future__ import annotations

import abc
import hashlib
import inspect
import logging
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING, Any, Protocol

from django.conf import settings
from django.contrib.auth import REDIRECT_FIELD_NAME
from django.core.files.base import File as DjangoFile
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseNotFound,
    HttpResponseRedirect,
)
from django.http.response import HttpResponseBase
from django.middleware.csrf import CsrfViewMiddleware
from django.template.context_processors import csrf
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import View

from sentry import options
from sentry.api.exceptions import DataSecrecyError
from sentry.api.utils import is_member_disabled_from_limit
from sentry.auth import access
from sentry.auth.superuser import is_active_superuser
from sentry.constants import ObjectStatus
from sentry.demo_mode.utils import is_demo_mode_enabled, is_demo_org
from sentry.hybridcloud.services.organization_mapping.model import RpcOrganizationMapping
from sentry.middleware.placeholder import placeholder_get_response
from sentry.models.avatars.base import AvatarBase
from sentry.models.organization import Organization, OrganizationStatus
from sentry.models.project import Project
from sentry.organizations.absolute_url import generate_organization_url, organization_absolute_url
from sentry.organizations.services.organization import (
    RpcOrganization,
    RpcOrganizationSummary,
    RpcUserOrganizationContext,
    organization_service,
)
from sentry.silo.base import SiloLimit, SiloMode
from sentry.types.cell import subdomain_is_locality
from sentry.users.services.user.service import user_service
from sentry.utils import auth
from sentry.utils.audit import create_audit_entry
from sentry.utils.auth import construct_link_with_query, is_valid_redirect
from sentry.utils.http import absolute_uri, is_using_customer_domain, origin_from_request
from sentry.web.constants import FOREVER_CACHE
from sentry.web.helpers import render_to_response

if TYPE_CHECKING:
    from sentry.hybridcloud.apigateway.cell_request_resolvers import CellRequestResolver

logger = logging.getLogger(__name__)
audit_logger = logging.getLogger("sentry.audit.ui")


class ViewSiloLimit(SiloLimit):
    def __init__(self, modes: SiloMode | Iterable[SiloMode], internal: bool = False) -> None:
        if isinstance(modes, SiloMode):
            modes = [modes]
        self.modes = frozenset(modes)
        self.internal = internal

    def modify_endpoint_class(self, decorated_class: type[View]) -> type:
        dispatch_override = self.create_override(decorated_class.dispatch)
        new_class = type(
            decorated_class.__name__,
            (decorated_class,),
            {
                "dispatch": dispatch_override,
                "silo_limit": self,
            },
        )
        new_class.__module__ = decorated_class.__module__
        return new_class

    def modify_endpoint_method(self, decorated_method: Callable[..., Any]) -> Callable[..., Any]:
        decorated = self.create_override(decorated_method)
        setattr(decorated, "silo_limit", self)

        return decorated

    def handle_when_unavailable(
        self,
        original_method: Callable[..., Any],
        current_mode: SiloMode,
        available_modes: Iterable[SiloMode],
    ) -> Callable[..., Any]:
        def handle(*args: Any, **kwargs: Any) -> HttpResponse:
            method, path = self._request_attrs(args, kwargs)
            mode_str = ", ".join(str(m) for m in available_modes)
            message = (
                f"Received {method} request at {path!r} to server in "
                f"{current_mode} mode. This view is available only in: {mode_str}"
            )
            if settings.FAIL_ON_UNAVAILABLE_API_CALL:
                raise self.AvailabilityError(message)
            else:
                logger.warning(message)
                return HttpResponseNotFound()

        return handle

    def _request_attrs(self, args: Iterable[Any], kwargs: Mapping[str, Any]) -> tuple[str, str]:
        for arg in args:
            if isinstance(arg, HttpRequest):
                return (arg.method or "unknown", arg.path)
        for value in kwargs.values():
            if isinstance(value, HttpRequest):
                return (value.method or "unknown", value.path)
        return ("unknown", "unknown")

    def __call__(self, decorated_obj: Any) -> Any:
        if isinstance(decorated_obj, type):
            if not issubclass(decorated_obj, View):
                raise ValueError("`@ViewSiloLimit` can decorate only View subclasses")
            return self.modify_endpoint_class(decorated_obj)

        if callable(decorated_obj):
            return self.modify_endpoint_method(decorated_obj)

        raise TypeError("`@ViewSiloLimit` must decorate a class or method")


class CellSiloView(ViewSiloLimit):
    def __init__(
        self, cell_resolver: CellRequestResolver | None = None, *args: bool, **kwargs: Any
    ) -> None:
        super().__init__([SiloMode.CELL], *args, **kwargs)
        self.cell_resolver = cell_resolver


control_silo_view = ViewSiloLimit([SiloMode.CONTROL])
"""
Apply to frontend views that exist in CONTROL Silo
If a request is received and the application is not in CONTROL/MONOLITH
mode a 404 will be returned.
"""


def cell_silo_view(
    decorated_obj: Any = None,
    *,
    cell_resolver: CellRequestResolver | None = None,
) -> Any:
    """
    Apply to frontend views that exist in Cell silo that are publicly accesible.

    By default, if a request is received and the application is not in CELL
    mode 404s will be returned.

    Optionally, a resolver class can be specified to allow Control Silo to
    dispatch a request to the correct cell, if possible.
    """
    limiter = CellSiloView(internal=False, cell_resolver=cell_resolver)
    if decorated_obj is not None:
        return limiter(decorated_obj)
    return limiter


all_silo_view = ViewSiloLimit([SiloMode.CELL, SiloMode.CONTROL, SiloMode.MONOLITH])
"""
Apply to frontend views that respond in both CONTROL and CELL mode.
"""


def internal_cell_silo_view(
    decorated_obj: Any = None, *, cell_resolver: CellRequestResolver | None = None
) -> Any:
    """
    Apply to frontend views that exist in CELL Silo
    and are not accessible via cell routing.
    This is generally for debug/development views.

    Optionally, a resolver class can be specified to allow Control Silo to
    dispatch a request to the correct cell, if possible.
    """
    limiter = CellSiloView(internal=True, cell_resolver=cell_resolver)
    if decorated_obj is not None:
        return limiter(decorated_obj)
    return limiter


class _HasRespond(Protocol):
    active_organization: RpcUserOrganizationContext | None

    def respond(
        self, template: str, context: dict[str, Any] | None = None, status: int = 200
    ) -> HttpResponseBase: ...


def _find_implicit_slug(request: HttpRequest) -> str | None:
    organization_slug = request.session.get("activeorg")
    if request.subdomain is not None and request.subdomain != organization_slug:
        # Customer domain is being used, set the subdomain as the requesting org slug.
        organization_slug = request.subdomain
    return organization_slug


def _try_superuser_org_lookup(
    organization_slug: str | None, request: HttpRequest
) -> RpcUserOrganizationContext | None:
    if organization_slug is not None and is_active_superuser(request):
        return organization_service.get_organization_by_slug(
            user_id=request.user.id, slug=organization_slug, only_visible=True
        )
    else:
        return None


def _try_demo_org_lookup(
    organization_slug: str, request: HttpRequest
) -> RpcUserOrganizationContext | None:
    """Let any signed-in user open a demo organization without being a member of it."""
    if not is_demo_mode_enabled():
        return None
    org_context = organization_service.get_organization_by_slug(
        user_id=request.user.id, slug=organization_slug, only_visible=True
    )
    if org_context is None or not is_demo_org(org_context.organization):
        return None
    return org_context


def _try_finding_org_from_slug(
    is_implicit: bool,
    organization_slug: str,
    organizations: list[RpcOrganizationMapping],
    request: HttpRequest,
) -> RpcUserOrganizationContext | None:
    try:
        backup_org = next(o for o in organizations if o.slug == organization_slug)
    except StopIteration:
        logger.info("Active organization [%s] not found in scope", organization_slug)
        if is_implicit:
            session = request.session
            if session and "activeorg" in session:
                del session["activeorg"]
        backup_org = None

    if backup_org is not None:
        return organization_service.get_organization_by_id(
            id=backup_org.id, user_id=request.user.id
        )
    return None


def _lookup_organizations(
    is_implicit: bool, organization_slug: str | None, request: HttpRequest
) -> tuple[RpcUserOrganizationContext | None, RpcOrganizationSummary | None]:
    active_organization = _try_superuser_org_lookup(organization_slug, request)
    backup_organization: RpcOrganizationSummary | None = None
    if active_organization is None and request.user.id is not None:
        organizations = user_service.get_organizations(user_id=request.user.id, only_visible=True)

        if organizations:
            backup_organization = organizations[0]
            if organization_slug:
                active_organization = _try_finding_org_from_slug(
                    is_implicit, organization_slug, organizations, request
                )
        if active_organization is None and organization_slug and not is_implicit:
            active_organization = _try_demo_org_lookup(organization_slug, request)
    return active_organization, backup_organization


# TODO(dcramer): move the implicit organization logic into its own class
# as it's only used in a single location and over complicates the rest of
# the code
def determine_active_organization(
    request: HttpRequest, organization_slug: str | None = None
) -> RpcUserOrganizationContext | None:
    """
    Using the current request and potentially optional organization_slug, 'determines'
    the current session for this mixin object's scope, placing it into the active_organization attribute.

    Generally this method only need be called once at the head of a request, as it can potentially have side
    effects in the user's session.  That said, when login occurs during a request, this method should be called
    be called again to refresh an active organization context.
    """

    if organization_slug is None:
        is_implicit = True
        organization_slug = _find_implicit_slug(request)
    else:
        is_implicit = False

    active_organization, backup_organization = _lookup_organizations(
        is_implicit, organization_slug, request
    )

    if active_organization is None and backup_organization:
        if not is_implicit:
            return None
        active_organization = organization_service.get_organization_by_id(
            id=backup_organization.id, user_id=request.user.id
        )

    if active_organization and active_organization.member:
        auth.set_active_org(request, active_organization.organization.slug)

    return active_organization


class OrganizationMixin:
    # This attribute will only be set once determine_active_organization is called.  Subclasses should likely invoke
    # that method, passing along the organization_slug context that might exist (or might not).
    active_organization: RpcUserOrganizationContext | None

    def is_not_2fa_compliant(
        self, request: HttpRequest, organization: RpcOrganization | Organization
    ) -> bool:
        if not organization.flags.require_2fa:
            return False

        if request.user.is_authenticated and request.user.has_2fa():
            return False

        if request.user.is_authenticated and request.user.is_sentry_app:
            return False

        if request.user.is_anonymous:
            return False

        if is_active_superuser(request):
            return False

        return True

    def is_member_disabled_from_limit(
        self, request: HttpRequest, organization: RpcUserOrganizationContext | RpcOrganization
    ) -> bool:
        return is_member_disabled_from_limit(request, organization)

    def get_active_project(
        self,
        request: HttpRequest,
        organization: RpcOrganization | Organization,
        project_id_or_slug: int | str,
    ) -> Project | None:
        try:
            project = Project.objects.get(
                slug__id_or_slug=project_id_or_slug, organization_id=organization.id
            )
        except Project.DoesNotExist:
            return None

        if project.status != ObjectStatus.ACTIVE:
            return None

        return project

    def redirect_to_org(self: _HasRespond, request: HttpRequest) -> HttpResponseBase:
        from sentry import features

        # TODO(dcramer): deal with case when the user cannot create orgs
        if self.active_organization:
            current_org_slug = self.active_organization.organization.slug
            url = Organization.get_url(current_org_slug)
            if is_using_customer_domain(request):
                url_prefix = generate_organization_url(request.subdomain)
                url = absolute_uri(url, url_prefix=url_prefix)
            elif features.has("system:multi-region"):
                # Go straight to the org's domain: the path-based URL would only redirect there again.
                url = organization_absolute_url(
                    has_customer_domain=True, slug=current_org_slug, path=url
                )
        elif not features.has("organizations:create"):
            session = getattr(request, "session", None)
            if session and (org_slug := session.get("activeorg")):
                active_organization = determine_active_organization(request, org_slug)
                if active_organization and active_organization.member:
                    url = reverse(
                        "sentry-organization-issue-list",
                        args=[active_organization.organization.slug],
                    )
                    if is_using_customer_domain(request):
                        url = absolute_uri(url, url_prefix=options.get("system.url-prefix"))
                    return HttpResponseRedirect(url)
                session.pop("activeorg", None)
            return self.respond("sentry/no-organization-access.html", status=403)
        else:
            url = reverse("sentry-organization-create")
            if is_using_customer_domain(request):
                url = absolute_uri(url)

            if is_using_customer_domain(request) and request.user and request.user.is_authenticated:
                requesting_org_slug = request.subdomain
                org_context = organization_service.get_organization_by_slug(
                    slug=requesting_org_slug,
                    only_visible=False,
                    user_id=request.user.id,
                    include_projects=False,
                    include_teams=False,
                )
                if org_context and org_context.organization:
                    if org_context.organization.status == OrganizationStatus.PENDING_DELETION:
                        url = reverse("sentry-customer-domain-restore-organization")
                    elif org_context.organization.status == OrganizationStatus.DELETION_IN_PROGRESS:
                        url_prefix = options.get("system.url-prefix")
                        url = reverse("sentry-organization-create")
                        return HttpResponseRedirect(absolute_uri(url, url_prefix=url_prefix))
                    else:
                        # If the user is a superuser, redirect them to the org's landing page (e.g. issues page)
                        if request.user.is_superuser:
                            url = Organization.get_url(requesting_org_slug)
                        else:
                            url = reverse("sentry-auth-organization", args=[requesting_org_slug])
                    url_prefix = generate_organization_url(requesting_org_slug)
                    url = absolute_uri(url, url_prefix=url_prefix)

        return HttpResponseRedirect(url)


class BaseView(View, OrganizationMixin):
    auth_required = True

    csrf_protect = True

    def __init__(
        self,
        auth_required: bool | None = None,
        csrf_protect: bool | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        if auth_required is not None:
            self.auth_required = auth_required
        if csrf_protect is not None:
            self.csrf_protect = csrf_protect
        super().__init__(*args, **kwargs)

    @method_decorator(csrf_exempt)
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        """
        A note on the CSRF protection process.

        Because the CSRF decorators don't work well with view subclasses, we
        allow them to control whether a CSRF check is done by setting
        self.csrf_protect. This has a couple of implications:

        1. We need to mark this method as @csrf_exempt so that when the CSRF
           middleware checks it as part of the regular middleware sequence, it
           always passes.
        2. If self.csrf_protect is set, we will re-run the CSRF check ourselves
           using CsrfViewMiddleware().process_view()
        3. But first we must remove the csrf_exempt attribute that was set by
           the decorator so that the middleware doesn't shortcut and pass the
           check unconditionally again.

        """
        organization_slug = kwargs.get("organization_slug", None)
        if (
            request
            and is_using_customer_domain(request)
            and not subdomain_is_locality(request)
            and organization_slug is None
        ):
            organization_slug = request.subdomain
        self.active_organization = self.get_active_organization(request, organization_slug)

        if self.csrf_protect:
            # Debug logging for CSRF issues on auth paths
            if request.path.startswith("/auth/"):
                csrf_cookie = request.COOKIES.get(settings.CSRF_COOKIE_NAME, "")
                logger.info(
                    "csrf.auth_request",
                    extra={
                        "path": request.path,
                        "method": request.method,
                        "ip_address": request.META.get("REMOTE_ADDR"),
                        "csrf_cookie_present": bool(csrf_cookie),
                        "csrf_cookie_hash": (
                            hashlib.sha256(csrf_cookie.encode()).hexdigest()[:8]
                            if csrf_cookie
                            else None
                        ),
                        "session_key_hash": (
                            hashlib.sha256(
                                (request.session.session_key or "").encode()
                            ).hexdigest()[:8]
                            if hasattr(request, "session") and request.session
                            else None
                        ),
                        "user_id": (
                            getattr(request.user, "id", None) if hasattr(request, "user") else None
                        ),
                    },
                )
            try:
                del self.dispatch.__func__.csrf_exempt  # type: ignore[attr-defined]  # python/mypy#14123
            except AttributeError:
                pass
            response = self.test_csrf(request)
            if response:
                return response

        if (
            is_using_customer_domain(request)
            and "organization_slug" in inspect.signature(self.convert_args).parameters
            and "organization_slug" not in kwargs
        ):
            # In customer domain contexts, we will need to pre-populate the organization_slug keyword argument.
            kwargs["organization_slug"] = organization_slug

        if self.is_auth_required(request, *args, **kwargs):
            return self.handle_auth_required(request, *args, **kwargs)

        args, kwargs = self.convert_args(request, *args, **kwargs)

        try:
            request.access = self.get_access(request, *args, **kwargs)
        except DataSecrecyError:
            return render_to_response(
                "sentry/data-secrecy.html",
                context={"organization_slug": organization_slug},
                status=403,
                request=request,
            )

        if not self.has_permission(request, *args, **kwargs):
            return self.handle_permission_required(request, *args, **kwargs)

        if "organization" in kwargs:
            org = kwargs["organization"]
            if self.is_member_disabled_from_limit(request, org):
                return self.handle_disabled_member(org)
            if self.is_not_2fa_compliant(request, org):
                return self.handle_not_2fa_compliant(request, *args, **kwargs)

        self.request = request
        self.default_context = self.get_context_data(request, *args, **kwargs)

        return self.handle(request, *args, **kwargs)

    def get_active_organization(
        self, request: HttpRequest, organization_slug: str | None
    ) -> RpcUserOrganizationContext | None:
        return determine_active_organization(request, organization_slug)

    def test_csrf(self, request: HttpRequest) -> HttpResponseBase | None:
        middleware = CsrfViewMiddleware(placeholder_get_response)
        return middleware.process_view(request, self.dispatch, (request,), {})

    def get_access(self, request: HttpRequest, *args: Any, **kwargs: Any) -> access.Access:
        return access.DEFAULT

    def convert_args(
        self, request: HttpRequest, *args: Any, **kwargs: Any
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        return (args, kwargs)

    def handle(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        return super().dispatch(request, *args, **kwargs)

    def is_auth_required(self, request: HttpRequest, *args: Any, **kwargs: Any) -> bool:
        return self.auth_required and not (request.user.is_authenticated and request.user.is_active)

    def handle_auth_required(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        auth.initiate_login(request, next_url=request.get_full_path())
        if "organization_slug" in kwargs:
            redirect_to = reverse("sentry-auth-organization", args=[kwargs["organization_slug"]])
        else:
            redirect_to = auth.get_login_url()
        query_params = {
            "referrer": request.GET.get("referrer"),
            REDIRECT_FIELD_NAME: request.GET.get(REDIRECT_FIELD_NAME),
        }
        redirect_uri = construct_link_with_query(path=redirect_to, query_params=query_params)
        return self.redirect(redirect_uri, headers={"X-Robots-Tag": "noindex, nofollow"})

    def has_permission(self, request: HttpRequest, *args: Any, **kwargs: Any) -> bool:
        return True

    def handle_permission_required(
        self, request: HttpRequest, *args: Any, **kwargs: Any
    ) -> HttpResponse:
        path = reverse("sentry-login")
        query_params = {
            "referrer": request.GET.get("referrer"),
            REDIRECT_FIELD_NAME: request.GET.get(REDIRECT_FIELD_NAME),
        }

        redirect_uri = construct_link_with_query(path=path, query_params=query_params)
        return self.redirect(redirect_uri)

    def handle_not_2fa_compliant(
        self, request: HttpRequest, *args: Any, **kwargs: Any
    ) -> HttpResponse:
        redirect_uri = self.get_not_2fa_compliant_url(request, *args, **kwargs)
        return self.redirect(redirect_uri)

    def get_not_2fa_compliant_url(self, request: HttpRequest, *args: Any, **kwargs: Any) -> str:
        return reverse("sentry-account-settings-security")

    def get_context_data(self, request: HttpRequest, **kwargs: Any) -> dict[str, Any]:
        return csrf(request)

    def respond(
        self, template: str, context: dict[str, Any] | None = None, status: int = 200
    ) -> HttpResponse:
        default_context = self.default_context
        if context:
            default_context.update(context)

        return render_to_response(template, default_context, self.request, status=status)

    def redirect(self, url: str, headers: Mapping[str, str] | None = None) -> HttpResponseRedirect:
        res = HttpResponseRedirect(url)
        if headers:
            for k, v in headers.items():
                res[k] = v
        return res

    def create_audit_entry(
        self, request: HttpRequest, transaction_id: int | None = None, **kwargs: Any
    ) -> object:
        return create_audit_entry(request, transaction_id, audit_logger, **kwargs)

    def handle_disabled_member(self, organization: Organization) -> HttpResponse:
        redirect_uri = reverse("sentry-organization-disabled-member", args=[organization.slug])
        return self.redirect(redirect_uri)


def is_api_caller(request: HttpRequest) -> bool:
    # These pages are for signed-in people. Tokens and requests from our own services belong on
    # the API, which applies their limits.
    return getattr(request, "auth", None) is not None or auth.is_user_from_viewer_context(request)


class AbstractOrganizationView(BaseView, abc.ABC):
    """
    The 'organization' keyword argument is automatically injected into the resulting dispatch, but currently the
    typing of 'organization' will vary based on the subclass.  It may either be an RpcOrganization or an orm
    Organization based on the subclass.  Be mindful during this transition of the typing.
    """

    required_scope: str | None = None
    valid_sso_required = True

    def get_access(self, request: HttpRequest, *args: Any, **kwargs: Any) -> access.Access:
        if self.active_organization is None:
            return access.DEFAULT
        return access.from_request_org_and_scopes(
            request=request, rpc_user_org_context=self.active_organization
        )

    def get_context_data(  # type: ignore[override]
        self, request: HttpRequest, organization: RpcOrganization | Organization, **kwargs: Any
    ) -> dict[str, Any]:
        context = super().get_context_data(request)
        context["organization"] = organization
        return context

    def has_permission(
        self,
        request: HttpRequest,
        organization: RpcOrganization | Organization | None,
        *args: Any,
        **kwargs: Any,
    ) -> bool:
        if organization is None:
            return False
        if isinstance(
            request.access, access.DemoOrganizationViewerAccess
        ) and request.method not in ("GET", "HEAD", "OPTIONS"):
            return False
        if self.valid_sso_required:
            if request.access.requires_sso and not request.access.sso_is_valid:
                return False
            if self.needs_sso(request, organization):
                return False
        if self.required_scope and not request.access.has_scope(self.required_scope):
            logger.info(
                "User %s does not have %s permission to access organization %s",
                request.user,
                self.required_scope,
                organization,
            )
            return False
        return True

    def is_auth_required(
        self, request: HttpRequest, organization_slug: str | None = None, *args: Any, **kwargs: Any
    ) -> bool:
        if is_api_caller(request):
            return True

        result = super().is_auth_required(request, *args, **kwargs)
        if result:
            return result

        if organization_slug is None and request.subdomain:
            organization_slug = request.subdomain

        # if the user is attempting to access an organization that *may* be
        # accessible if they simply re-authenticate, we want to allow that
        # this opens up a privacy hole, but the pros outweigh the cons
        if not organization_slug:
            return False

        if not self.active_organization:
            # Require auth if we there is an organization associated with the slug that we just cannot access
            # for some reason.
            return (
                organization_service.check_organization_by_slug(
                    slug=organization_slug, only_visible=True
                )
                is not None
            )

        return False

    def handle_auth_required(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if is_api_caller(request):
            return HttpResponse(
                "This page requires a signed-in browser session. Use the API instead.",
                status=403,
                content_type="text/plain",
            )
        return super().handle_auth_required(request, *args, **kwargs)

    def handle_permission_required(
        self,
        request: HttpRequest,
        organization: Organization | RpcOrganization | None,
        *args: Any,
        **kwargs: Any,
    ) -> HttpResponse:
        query_params = {
            "referrer": request.GET.get("referrer"),
        }
        if organization and self.needs_sso(request, organization):
            logger.info(
                "access.must-sso",
                extra={"organization_id": organization.id, "user_id": request.user.id},
            )
            auth.initiate_login(request)
            path = reverse("sentry-auth-organization", args=[organization.slug])

            request_path = request.get_full_path()

            after_login_redirect = (
                request_path
                if is_valid_redirect(request_path, allowed_hosts=(request.get_host(),))
                else None
            )
            query_params[REDIRECT_FIELD_NAME] = after_login_redirect
            redirect_uri = construct_link_with_query(path=path, query_params=query_params)

        else:
            path = None
            if is_using_customer_domain(request):
                # In the customer domain world, if an organziation is pending deletion, we redirect the user to the
                # organization restoration page.
                org_context = organization_service.get_organization_by_slug(
                    slug=request.subdomain, only_visible=False, user_id=request.user.id
                )
                if org_context and org_context.member:
                    if org_context.organization.status == OrganizationStatus.PENDING_DELETION:
                        url_base = generate_organization_url(org_context.organization.slug)
                        restore_org_path = reverse("sentry-customer-domain-restore-organization")
                        path = f"{url_base}{restore_org_path}"
                    elif org_context.organization.status == OrganizationStatus.DELETION_IN_PROGRESS:
                        url_base = options.get("system.url-prefix")
                        create_org_path = reverse("sentry-organization-create")
                        path = f"{url_base}{create_org_path}"
            if not path:
                path = reverse("sentry-login")
            redirect_uri = construct_link_with_query(path=path, query_params=query_params)
        return self.redirect(redirect_uri)

    def needs_sso(self, request: HttpRequest, organization: Organization | RpcOrganization) -> bool:
        if not organization:
            return False
        # XXX(dcramer): this branch should really never hit
        if not request.user.is_authenticated:
            return False
        if not self.valid_sso_required:
            return False
        return auth.must_complete_sso(request, request.access, organization.id)

    @abc.abstractmethod
    def _get_organization(self) -> Organization | RpcOrganization | None:
        raise NotImplementedError

    def convert_args(
        self, request: HttpRequest, organization_slug: str | None = None, *args: Any, **kwargs: Any
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        if "organization" not in kwargs:
            kwargs["organization"] = self._get_organization()

        return super().convert_args(request, *args, **kwargs)


class OrganizationView(AbstractOrganizationView):
    """
    A view which has direct ORM access to organization objects.  Only endpoints that exist in the
    region silo should use this class.
    """

    def _get_organization(self) -> Organization | None:
        if not self.active_organization:
            return None
        try:
            return Organization.objects.get(id=self.active_organization.organization.id)
        except Organization.DoesNotExist:
            return None
        except SiloLimit.AvailabilityError as e:
            raise SiloLimit.AvailabilityError(
                f"{type(self).__name__} should extend ControlSiloOrganizationView?"
            ) from e


class ControlSiloOrganizationView(AbstractOrganizationView):
    """A view which accesses organization objects over RPC.

    Only endpoints on the control silo should use this class (but it works anywhere).
    """

    def _get_organization(self) -> RpcOrganization | None:
        return self.active_organization.organization if self.active_organization else None


class ProjectView(OrganizationView):
    """
    Any view acting on behalf of a project should inherit from this base and the
    matching URL pattern must pass 'org_slug' as well as 'project_id_or_slug'.

    Three keyword arguments are added to the resulting dispatch:

    - organization
    - project
    """

    def get_context_data(  # type: ignore[override]
        self, request: HttpRequest, organization: Organization, project: Project, **kwargs: Any
    ) -> dict[str, Any]:
        from sentry.api.serializers import serialize

        context = super().get_context_data(request, organization)
        context["project"] = project
        context["processing_issues"] = serialize(project).get("processingIssues", 0)
        return context

    def has_permission(  # type: ignore[override]
        self,
        request: HttpRequest,
        organization: Organization,
        project: Project | None,
        *args: Any,
        **kwargs: Any,
    ) -> bool:
        if project is None:
            return False
        rv = super().has_permission(request, organization)
        if not rv:
            return rv

        teams = list(project.teams.all())

        if self.required_scope:
            if not any(request.access.has_team_scope(team, self.required_scope) for team in teams):
                logger.info(
                    "User %s does not have %s permission to access project %s",
                    request.user,
                    self.required_scope,
                    project,
                )
                return False
        elif not any(request.access.has_team_access(team) for team in teams):
            logger.info("User %s does not have access to project %s", request.user, project)
            return False
        return True

    def convert_args(  # type: ignore[override]
        self,
        request: HttpRequest,
        organization_slug: str,
        project_id_or_slug: int | str,
        *args: Any,
        **kwargs: Any,
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        organization: Organization | None = None
        active_project: Project | None = None
        if self.active_organization:
            organization = self._get_organization()

            if organization:
                active_project = self.get_active_project(
                    request=request,
                    organization=organization,
                    project_id_or_slug=project_id_or_slug,
                )

        kwargs["project"] = active_project
        kwargs["organization"] = organization

        return args, kwargs


class AvatarPhotoView(View):
    model: type[AvatarBase]

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        avatar_id = kwargs["avatar_id"]
        try:
            avatar = self.model.objects.get(ident=avatar_id)
        except self.model.DoesNotExist:
            return HttpResponseNotFound()

        photo = avatar.get_file()
        if not photo:
            return HttpResponseNotFound()

        size_s = request.GET.get("s")
        if size_s:
            try:
                size = int(size_s)
                photo_file: bytes | DjangoFile[bytes] | None = avatar.get_cached_photo(size)
            except ValueError:
                return HttpResponseBadRequest()
        else:
            photo_file = photo.getfile()

        res = HttpResponse(photo_file, content_type="image/png")
        res["Cache-Control"] = FOREVER_CACHE

        origin = origin_from_request(request)
        if origin is None or origin == "null":
            res["Access-Control-Allow-Origin"] = "*"
        else:
            res["Access-Control-Allow-Origin"] = origin
            res["Vary"] = "Origin"

        return res
