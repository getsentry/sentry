from __future__ import annotations

import abc
import functools
import logging
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Never, Protocol, TypedDict, cast
from urllib.parse import quote as urlquote

import sentry_sdk
from django.conf import settings
from django.http import HttpResponse
from django.http.request import HttpRequest
from django.utils.module_loading import import_string
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.authentication import BaseAuthentication, SessionAuthentication
from rest_framework.exceptions import ParseError
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from sentry_sdk import Scope, traces

# I don't know why, but unless we declare these loggers earlier, we run into
# circular import errors.
logger = logging.getLogger(__name__)
audit_logger = logging.getLogger("sentry.audit.api")
api_access_logger = logging.getLogger("sentry.access.api")

from sentry import analytics, options, tsdb
from sentry.analytics.events.release_set_commits import ReleaseSetCommitsLocalEvent
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.client_kind import set_client_kind_attributes
from sentry.api.exceptions import (
    INSUFFICIENT_SCOPE_ATTR,
    InsufficientScope,
    StaffRequired,
    SuperuserRequired,
    UserRequired,
)
from sentry.api.helpers.deprecation import add_deprecated_fields_header, brown_out_deprecated_fields
from sentry.apidocs.hooks import HTTP_METHOD_NAME
from sentry.auth import access
from sentry.auth.principal import RequestPrincipal, acting_user_id, has_user, set_request_principal
from sentry.auth.scope_declaration import bind_endpoint_scope_declaration
from sentry.auth.staff import has_staff_option
from sentry.hybridcloud.apigateway.cell_request_resolvers import CellRequestResolver
from sentry.middleware import is_frontend_request
from sentry.models.organization import Organization
from sentry.organizations.absolute_url import generate_organization_url
from sentry.organizations.services.organization import RpcOrganization
from sentry.ratelimits.config import DEFAULT_RATE_LIMIT_CONFIG, RateLimitConfig
from sentry.seer import agent_token
from sentry.silo.base import SiloLimit, SiloMode
from sentry.snuba.query_sources import QuerySource
from sentry.utils import metrics
from sentry.utils.audit import create_audit_entry
from sentry.utils.cursors import Cursor, CursorResult
from sentry.utils.dates import to_datetime
from sentry.utils.http import (
    absolute_uri,
    is_credentialed_origin,
    is_using_customer_domain,
    is_valid_origin,
    origin_from_request,
)
from sentry.utils.sdk import capture_exception, merge_context_into_scope

if TYPE_CHECKING:
    from rest_framework.views import AsView, GenericView

    from sentry.models.auditlogentry import AuditLogEntry

from ..utils.pagination_factory import (
    annotate_span_with_pagination_args,
    clamp_pagination_per_page,
    get_cursor,
    get_paginator,
)
from .authentication import (
    AgentTokenAuthentication,
    ApiKeyAuthentication,
    OrgAuthTokenAuthentication,
    ServiceAccountTokenAuthentication,
    UserAuthTokenAuthentication,
    ViewerContextAuthentication,
    update_token_access_record,
)
from .paginator import BadPaginationError, MissingPaginationError, Paginator
from .permissions import (
    NoPermission,
    StaffPermission,
    SuperuserOrStaffFeatureFlaggedPermission,
    SuperuserPermission,
)

__all__ = [
    "Endpoint",
    "StatsMixin",
    "control_silo_endpoint",
    "cell_silo_endpoint",
    "all_silo_endpoint",
    "internal_cell_silo_endpoint",
    "internal_all_silo_endpoint",
    "internal_control_silo_endpoint",
]

PAGINATION_DEFAULT_PER_PAGE = 100

ONE_MINUTE = 60
ONE_HOUR = ONE_MINUTE * 60
ONE_DAY = ONE_HOUR * 24

# A reasonable `Endpoint.max_acceptable_duration` (in seconds) for endpoints with no known reason
# to be slow. Endpoints have no budget unless they set one; use this when opting in without a
# more specific value. This value may change, so use an explicit number when the budget was
# chosen for that endpoint.
DEFAULT_DURATION_BUDGET = 3.0

CURSOR_LINK_HEADER = (
    '<{uri}&cursor={cursor}>; rel="{name}"; results="{has_results}"; cursor="{cursor}"'
)

DEFAULT_AUTHENTICATION = (
    *map(import_string, settings.SENTRY_EXTRA_API_AUTHENTICATION),
    UserAuthTokenAuthentication,
    OrgAuthTokenAuthentication,
    ServiceAccountTokenAuthentication,
    AgentTokenAuthentication,
    ApiKeyAuthentication,
    ViewerContextAuthentication,
    SessionAuthentication,
)


def _with_endpoint_scope(
    func: Callable[..., Response],
) -> Callable[..., Response]:
    @functools.wraps(func)
    def wrapper(self: Endpoint, request: Request, *args: Any, **kwargs: Any) -> Response:
        assert request.method is not None
        endpoint = f"{type(self).__module__}.{type(self).__qualname__}"
        with bind_endpoint_scope_declaration(
            endpoint=endpoint,
            method=request.method,
            permission_classes=self.permission_classes,
        ):
            # A forked scope (rather than the isolation scope) guarantees the tag is dropped when
            # dispatch returns, so it can't leak into in-process callers such as tasks or other
            # endpoints.
            with sentry_sdk.new_scope() as scope:
                scope.set_tag("endpoint_owner", self.owner.value)
                return func(self, request, *args, **kwargs)

    return wrapper


class _CorsView(Protocol):
    def _allowed_methods(self) -> list[str]: ...


def allow_cors_options(func: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """
    Decorator that adds automatic handling of OPTIONS requests for CORS

    If the request is OPTIONS (i.e. pre flight CORS) construct a OK (200) response
    in which we explicitly enable the caller and add the custom headers that we support
    For other requests just add the appropriate CORS headers

    :param func: the original request handler
    :return: a request handler that shortcuts OPTIONS requests and just returns an OK (CORS allowed)
    """

    @functools.wraps(func)
    def allow_cors_options_wrapper(
        self: _CorsView, request: Request, *args: Any, **kwargs: Any
    ) -> HttpResponse:
        response: HttpResponse
        if request.method == "OPTIONS":
            response = HttpResponse(status=200)
            response["Access-Control-Max-Age"] = "3600"  # don't ask for options again for 1 hour
        else:
            response = func(self, request, *args, **kwargs)

        return apply_cors_headers(
            request=request, response=response, allowed_methods=self._allowed_methods()
        )

    return allow_cors_options_wrapper


def apply_cors_headers(
    request: HttpRequest, response: HttpResponse, allowed_methods: list[str] | None = None
) -> HttpResponse:
    if allowed_methods is None:
        allowed_methods = []
    allow = ", ".join(allowed_methods)
    if not allow or "*" in allow:
        with sentry_sdk.isolation_scope() as scope:
            scope.set_level("warning")
            scope.set_context(
                "cors_headers",
                {
                    "url": request.path,
                    "method": request.method,
                    "origin": request.META.get("HTTP_ORIGIN", ""),
                    "allow": allow,
                },
            )
            sentry_sdk.capture_message("api.cors.no_methods")

    response["Allow"] = allow
    response["Access-Control-Allow-Methods"] = allow
    response["Access-Control-Allow-Headers"] = (
        "X-Sentry-Auth, X-Requested-With, Origin, Accept, "
        "Content-Type, Authentication, Authorization, Content-Encoding, "
        "sentry-trace, baggage, X-CSRFToken, Idempotency-Key"
    )
    response["Access-Control-Expose-Headers"] = (
        "X-Sentry-Error, X-Sentry-Direct-Hit, X-Hits, X-Max-Hits, Endpoint, Retry-After, Link"
    )

    if request.META.get("HTTP_ORIGIN") == "null":
        # if ORIGIN header is explicitly specified as 'null' leave it alone
        origin: str | None = "null"
    else:
        origin = origin_from_request(request)

    if origin is None or origin == "null":
        response["Access-Control-Allow-Origin"] = "*"
    else:
        response["Access-Control-Allow-Origin"] = origin

    # TODO: Remove legacy_allowed and api.cors.enforce-credentialed-origins once
    # the logs show enforcement is safe, leaving only is_credentialed_origin.
    basehost = settings.SENTRY_BASE_HOSTNAME
    legacy_allowed = bool(
        basehost
        and origin
        and "," not in origin
        and (
            origin.endswith(("://" + basehost, "." + basehost))
            or origin in settings.ALLOWED_CREDENTIAL_ORIGINS
        )
    )
    allowed = is_credentialed_origin(origin)
    if legacy_allowed and not allowed:
        enforce = options.get("api.cors.enforce-credentialed-origins")
        logger.info(
            "api.cors.credentials_denied",
            extra={"origin": origin, "path": request.path, "enforced": enforce},
        )
        metrics.incr("api.cors.credentials_denied", tags={"enforced": enforce})
        if not enforce:
            allowed = True

    if allowed:
        response["Access-Control-Allow-Credentials"] = "true"

    return response


class BaseEndpointMixin(abc.ABC):
    """
    Inherit from this class when adding mixin classes that call `Endpoint` methods. This allows typing to
    work correctly
    """

    @abc.abstractmethod
    def create_audit_entry(
        self,
        request: Request,
        transaction_id: int | str | None = None,
        *,
        data: dict[str, Any],
        **kwargs: Any,
    ) -> AuditLogEntry:
        pass

    @abc.abstractmethod
    def respond(self, context: object | None = None, **kwargs: Any) -> Response:
        pass

    @abc.abstractmethod
    def paginate(
        self,
        request: Request,
        on_results: Callable[..., object] | None = None,
        paginator: Any = None,
        paginator_cls: type[Any] = Paginator,
        default_per_page: int | None = None,
        max_per_page: int | None = None,
        cursor_cls: type[Cursor] = Cursor,
        response_cls: type[Response] = Response,
        response_kwargs: Mapping[str, Any] | None = None,
        count_hits: bool | None = None,
        **paginator_kwargs: Any,
    ) -> Response:
        pass


READ_ONLY_METHODS: frozenset[HTTP_METHOD_NAME] = frozenset({"GET", "HEAD", "OPTIONS"})


class Endpoint(APIView):
    # Note: the available renderer and parser classes can be found in conf/server.py.
    authentication_classes: tuple[type[BaseAuthentication], ...] = DEFAULT_AUTHENTICATION
    permission_classes: tuple[type[BasePermission], ...] = (NoPermission,)
    # Enable this for anonymous browser endpoints that rely on cookie-backed session state.
    # DRF only performs its own CSRF check after session authentication succeeds.
    csrf_protect = False

    cursor_name = "cursor"

    owner: ApiOwner = ApiOwner.UNOWNED
    # Request duration budgets are expressed in seconds. A mapping applies budgets only to the
    # listed HTTP methods; missing methods are not budgeted. See DEFAULT_DURATION_BUDGET.
    max_acceptable_duration: dict[HTTP_METHOD_NAME, float] | float | None = None
    publish_status: dict[HTTP_METHOD_NAME, ApiPublishStatus] = {}
    # Non-safe methods that a client may resend after a timeout or 5xx without
    # changing the outcome. Published as `x-sentry-idempotent`; see apidocs/README.md.
    # None means undeclared, which the schema build rejects for published writes.
    idempotent_methods: frozenset[HTTP_METHOD_NAME] | None = None
    # Methods that don't write to the org, so read scopes such as `bundle:read_only` scopes may
    # reach them. Add a non-safe method, as in `READ_ONLY_METHODS | {"POST"}`, only when it just
    # writes some metadata or data derived from what the caller can already read, such as when a
    # user last opened something, who viewed a replay, a Seer run that returns an unsaved draft, or
    # a data export. tests/sentry/auth/test_scope_bundles.py checks every other method.
    read_only_methods: frozenset[HTTP_METHOD_NAME] = READ_ONLY_METHODS
    # How each method's request names the projects whose data it returns or changes,
    # for clients that limit a caller to some projects. Published as
    # `x-sentry-project-scope`; see apidocs/README.md. The schema build derives "path"
    # and "filter", so endpoints mostly declare "org-metadata" and "response:" values.
    project_scope: dict[HTTP_METHOD_NAME, str] = {}
    rate_limits: RateLimitConfig | Callable[..., RateLimitConfig] = DEFAULT_RATE_LIMIT_CONFIG
    enforce_rate_limit: bool = settings.SENTRY_RATELIMITER_ENABLED
    # Origins that serve this endpoint, for the API docs; the schema build adds the base path.
    servers: list[dict[str, Any]] | None = None
    # For endpoints people may call with any credential, API tokens included, but a caller
    # with no user (e.g. a service account) may not: it gets a 403 user-required, counted
    # in api.user_required. Browser-only endpoints use SessionNoAuthTokenAuthentication,
    # which refuses every token; for one user-only path, call require_user(request).
    requires_user: bool = False

    @classmethod
    def as_view(cls, **initkwargs: Any) -> AsView[GenericView]:
        view = super().as_view(**initkwargs)
        if cls.csrf_protect:
            view.csrf_exempt = False
        return view

    def build_cursor_link(self, request: HttpRequest, name: str, cursor: Cursor) -> str:
        if request.GET.get("cursor") is None:
            querystring = request.GET.urlencode()
        else:
            mutable_query_dict = request.GET.copy()
            mutable_query_dict.pop("cursor")
            querystring = mutable_query_dict.urlencode()

        url_prefix = (
            generate_organization_url(request.subdomain)
            if is_using_customer_domain(request)
            else None
        )
        base_url = absolute_uri(urlquote(request.path), url_prefix=url_prefix)

        if querystring:
            base_url = f"{base_url}?{querystring}"
        else:
            base_url = f"{base_url}?"

        return CURSOR_LINK_HEADER.format(
            uri=base_url,
            cursor=str(cursor),
            name=name,
            has_results="true" if bool(cursor) else "false",
        )

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        principal: RequestPrincipal = request.user
        if self.requires_user and principal.is_authenticated and not has_user(principal):
            raise UserRequired()

    def convert_args(
        self, request: Request, *args: Any, **kwargs: Any
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        return (args, kwargs)

    def permission_denied(
        self, request: Request, message: str | None = None, code: str | None = None
    ) -> Never:
        """
        Raise a specific superuser exception if the user can become superuser
        and the only permission class is SuperuserPermission. Otherwise, raises
        the appropriate exception according to parent DRF function.
        """
        required_scopes = getattr(request, INSUFFICIENT_SCOPE_ATTR, None)

        # TODO(jstanley): Temporary logging to explain agent-token 401s. A denial becomes a
        # 403 insufficient_scope challenge only when required_scopes is set; otherwise DRF
        # downgrades it to a bare 401 whenever no authenticator claimed the request. Since
        # the write-approval flow keys on the 403, the downgrade silently forecloses it.
        # Remove once the auth issue is resolved.
        #
        # Scoped to agent-authenticated requests, and free of request-derived strings.
        # Every permission denial in the product passes through here, so logging them all
        # would put a line carrying the org and project slugs -- `request.path` -- on
        # ordinary customer traffic, for a question only agent tokens raise. The endpoint
        # class names the route without naming the customer.
        auth = getattr(request, "auth", None)
        if agent_token.is_agent_auth(auth):
            logger.warning(
                "api.permission_denied",
                extra={
                    "endpoint": type(self).__name__,
                    "method": request.method,
                    "required_scopes": sorted(required_scopes) if required_scopes else None,
                    "auth_kind": getattr(auth, "kind", None),
                    "auth_scopes": sorted(getattr(auth, "scopes", None) or []),
                    "successful_authenticator": (
                        type(request.successful_authenticator).__name__
                        if request.successful_authenticator
                        else None
                    ),
                    "user_authenticated": request.user.is_authenticated,
                    "permission_classes": [type(p).__name__ for p in self.get_permissions()],
                },
            )

        if required_scopes:
            # A token was denied for insufficient scope; surface the RFC 6750 challenge.
            raise InsufficientScope(required_scopes)

        permissions = self.get_permissions()
        if request.user.is_authenticated and len(permissions) == 1:
            permission_cls = permissions[0]
            enforce_staff_permission = has_staff_option(request.user)

            # TODO(schew2381): Remove SuperuserOrStaffFeatureFlaggedPermission
            # from isinstance checks once feature flag is removed.
            if enforce_staff_permission:
                is_staff_user = request.user.is_staff
                has_only_staff_permission = isinstance(
                    permission_cls, (StaffPermission, SuperuserOrStaffFeatureFlaggedPermission)
                )

                if is_staff_user and has_only_staff_permission:
                    raise StaffRequired()
            else:
                is_superuser_user = request.user.is_superuser
                has_only_superuser_permission = isinstance(
                    permission_cls, (SuperuserPermission, SuperuserOrStaffFeatureFlaggedPermission)
                )

                if is_superuser_user and has_only_superuser_permission:
                    raise SuperuserRequired()

        super().permission_denied(request, message, code)

    def handle_exception_with_details(
        self,
        request: Request,
        exc: Exception,
        handler_context: Mapping[str, Any] | None = None,
        scope: Scope | None = None,
    ) -> Response:
        """
        Handle exceptions which arise while processing incoming API requests.

        :param request:          The incoming request.
        :param exc:              The exception raised during handling.
        :param handler_context:  (Optional) Extra data which will be attached to the event sent to
                                 Sentry, under the "Request Handler Data" heading.
        :param scope:            (Optional) A `Scope` object containing extra data which will be
                                 attached to the event sent to Sentry.

        :returns: A 500 response including the event id of the captured Sentry event.
        """
        if isinstance(exc, UserRequired):
            # Shows which endpoints callers with no user behind them still can't use.
            metrics.incr("api.user_required", tags={"endpoint": type(self).__name__})
        try:
            # Django REST Framework's built-in exception handler. If `settings.EXCEPTION_HANDLER`
            # exists and returns a response, that's used. Otherwise, `exc` is just re-raised
            # and caught below.
            response = self.handle_exception(exc)
        except Exception as err:
            import sys
            import traceback

            sys.stderr.write(traceback.format_exc())

            scope = scope or sentry_sdk.Scope()
            if handler_context:
                merge_context_into_scope("Request Handler Data", handler_context, scope)
            event_id = capture_exception(err, scope=scope)

            response_body = {
                "detail": "Something went wrong on our end. Try again in a few minutes.",
                "errorId": event_id,
            }
            response = Response(response_body, status=500)
            response.exception = True

        return response

    def create_audit_entry(
        self,
        request: Request,
        transaction_id: int | str | None = None,
        *,
        data: dict[str, Any],
        **kwargs: Any,
    ) -> AuditLogEntry:
        return create_audit_entry(request, transaction_id, audit_logger, data=data, **kwargs)

    def initialize_request(self, request: HttpRequest, *args: Any, **kwargs: Any) -> Request:
        # XXX: Since DRF 3.x, when the request is passed into
        # `initialize_request` it's set as an internal variable on the returned
        # request. Then when we call `rv.auth` it attempts to authenticate,
        # fails and sets `user` and `auth` to None on the internal request. We
        # keep track of these here and reassign them as needed.
        orig_auth = getattr(request, "auth", None)
        orig_user = getattr(request, "user", None)
        rv = super().initialize_request(request, *args, **kwargs)
        # If our request is being made via our internal API client, we need to
        # stitch back on auth and user information
        if getattr(request, "__from_api_client__", False):
            auth = orig_auth if rv.auth is None else rv.auth
            user = orig_user if rv.user is None else rv.user
            set_request_principal(rv, user, auth)
        return rv

    def finalize_response(
        self, request: Request, response: Response, *args: Any, **kwargs: Any
    ) -> Response:
        response = super().finalize_response(request, response, *args, **kwargs)
        # these run after dispatch's error handling, so a raise here would 500 the request.
        # a deprecation must never fail the request it's attached to
        try:
            add_deprecated_fields_header(type(self), request, response)
        except Exception:
            logger.exception("api.deprecated_fields.failed")
        try:
            brown_out_deprecated_fields(type(self), request, response, kwargs)
        except Exception:
            logger.exception("api.deprecated_fields.brownout_failed")
        return response

    def has_pagination(self, response: Response) -> bool:
        # If response is paginated, it will have a "Link" header
        return response.headers.get("Link") is not None

    @csrf_exempt
    @allow_cors_options
    @_with_endpoint_scope
    def dispatch(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """
        Identical to rest framework's dispatch except we add the ability
        to convert arguments (for common URL params).
        """
        with traces.start_span(
            name=type(self).__name__, attributes={"sentry.op": "base.dispatch.setup"}
        ):
            self.args = args
            self.kwargs = kwargs
            request = self.initialize_request(request, *args, **kwargs)
            # XXX: without this seemingly useless access to `.body` we are
            # unable to access `request.body` later on due to `rest_framework`
            # loading the request body via `request.read()`
            request.body
            self.request = request
            self.headers = self.default_response_headers  # deprecate?

        if request.META.get("HTTP_REFERER"):
            sentry_sdk.set_tag("http.referer", request.META.get("HTTP_REFERER"))
            sentry_sdk.get_isolation_scope().set_attribute(
                "http.referer", request.META.get("HTTP_REFERER", "")
            )

        start_time = time.time()

        origin = request.META.get("HTTP_ORIGIN", "null")
        # A "null" value should be treated as no Origin for us.
        # See RFC6454 for more information on this behavior.
        if origin == "null":
            origin = None

        try:
            with traces.start_span(
                name=type(self).__name__, attributes={"sentry.op": "base.dispatch.request"}
            ):
                if origin:
                    if request.auth:
                        allowed_origins = request.auth.get_allowed_origins()
                    else:
                        allowed_origins = None
                    if not is_valid_origin(origin, allowed=allowed_origins):
                        response = Response(f"Invalid origin: {origin}", status=400)
                        self.response = self.finalize_response(request, response, *args, **kwargs)
                        return self.response

                if request.auth:
                    update_token_access_record(request.auth)

                self.initial(request, *args, **kwargs)

                if getattr(request, "access", None) is None:
                    # setup default access
                    request.access = access.from_request(request)

                # Get the appropriate handler method
                assert request.method is not None
                method = request.method.lower()
                if method in self.http_method_names and hasattr(self, method):
                    handler = getattr(self, method)

                    # Only convert args when using defined handlers
                    (args, kwargs) = self.convert_args(request, *args, **kwargs)
                    self.args = args
                    self.kwargs = kwargs

                    # Attribution is scoped to endpoints that resolve an organization;
                    # everything else is derived from the request. Both sources are
                    # conventions rather than contracts, so the result is type-checked.
                    organization = kwargs.get("organization") or getattr(
                        request, "organization", None
                    )
                    if isinstance(organization, (Organization, RpcOrganization)):
                        set_client_kind_attributes(request)
                else:
                    handler = self.http_method_not_allowed

            with traces.start_span(
                name=".".join(
                    getattr(part, "__name__", None) or str(part) for part in (type(self), handler)
                ),
                attributes={"sentry.op": "base.dispatch.execute"},
            ):
                response = handler(request, *args, **kwargs)

        except Exception as exc:
            response = self.handle_exception_with_details(request, exc)

        if origin:
            self.add_cors_headers(request, response)

        self.response = self.finalize_response(request, response, *args, **kwargs)

        if settings.SENTRY_API_RESPONSE_DELAY:
            duration = time.time() - start_time

            if duration < (settings.SENTRY_API_RESPONSE_DELAY / 1000.0):
                with traces.start_span(
                    name=type(self).__name__,
                    attributes={
                        "sentry.op": "base.dispatch.sleep",
                        "SENTRY_API_RESPONSE_DELAY": settings.SENTRY_API_RESPONSE_DELAY,
                    },
                ):
                    time.sleep(settings.SENTRY_API_RESPONSE_DELAY / 1000.0 - duration)

        # Only enforced in dev environment
        if settings.ENFORCE_PAGINATION:
            assert request.method is not None
            if request.method.lower() == "get":
                status = getattr(self.response, "status_code", 0)
                # Response can either be Response or HttpResponse, check if
                # it's value is an array and that it was an OK response
                if (
                    200 <= status < 300
                    and hasattr(self.response, "data")
                    and isinstance(self.response.data, list)
                ):
                    # if not paginated and not in  settings.SENTRY_API_PAGINATION_ALLOWLIST, raise error
                    if (
                        handler.__self__.__class__.__name__
                        not in settings.SENTRY_API_PAGINATION_ALLOWLIST
                        and not self.has_pagination(self.response)
                    ):
                        raise MissingPaginationError(handler.__func__.__qualname__)
        return self.response

    def add_cors_headers(self, request: Request, response: Response) -> None:
        response["Access-Control-Allow-Origin"] = request.META["HTTP_ORIGIN"]
        response["Access-Control-Allow-Methods"] = ", ".join(self.http_method_names)

    def add_cursor_headers(
        self, request: Request, response: Response, cursor_result: CursorResult[Any]
    ) -> None:
        if cursor_result.hits is not None:
            response["X-Hits"] = cursor_result.hits
        if cursor_result.max_hits is not None:
            response["X-Max-Hits"] = cursor_result.max_hits
        response["Link"] = ", ".join(
            [
                self.build_cursor_link(request, "previous", cursor_result.prev),
                self.build_cursor_link(request, "next", cursor_result.next),
            ]
        )

    def respond(self, context: object | None = None, **kwargs: Any) -> Response:
        return Response(context, **kwargs)

    def respond_with_text(self, text: str) -> Response:
        return self.respond({"text": text})

    def get_per_page(
        self, request: Request, default_per_page: int | None = None, max_per_page: int | None = None
    ) -> int:
        default_per_page = default_per_page or PAGINATION_DEFAULT_PER_PAGE
        max_per_page = max_per_page or 100

        try:
            return clamp_pagination_per_page(
                request.GET.get("per_page", default_per_page),
                default_per_page=default_per_page,
                max_per_page=max_per_page,
            )
        except ValueError as e:
            raise ParseError(detail=str(e))

    def get_cursor_from_request(
        self, request: Request, cursor_cls: type[Cursor] = Cursor
    ) -> Cursor | None:
        try:
            return get_cursor(request.GET.get(self.cursor_name), cursor_cls)
        except ValueError as e:
            raise ParseError(detail=str(e))

    def paginate(
        self,
        request: Request,
        on_results: Callable[..., object] | None = None,
        paginator: Any = None,
        paginator_cls: type[Any] = Paginator,
        default_per_page: int | None = None,
        max_per_page: int | None = None,
        cursor_cls: type[Cursor] = Cursor,
        response_cls: type[Response] = Response,
        response_kwargs: Mapping[str, Any] | None = None,
        count_hits: bool | None = None,
        **paginator_kwargs: Any,
    ) -> Response:
        try:
            per_page = self.get_per_page(request, default_per_page, max_per_page)
            cursor = self.get_cursor_from_request(request, cursor_cls)
            with traces.start_span(
                name=type(self).__name__,
                attributes={"sentry.op": "base.paginate.get_result"},
            ) as span:
                annotate_span_with_pagination_args(span, per_page)
                paginator = get_paginator(paginator, paginator_cls, paginator_kwargs)
                result_args = dict(count_hits=count_hits) if count_hits is not None else dict()
                cursor_result = paginator.get_result(
                    limit=per_page,
                    cursor=cursor,
                    **result_args,
                )
        except BadPaginationError as e:
            raise ParseError(detail=str(e))

        if response_kwargs is None:
            response_kwargs = {}

        # map results based on callback
        if on_results:
            with traces.start_span(
                name=type(self).__name__,
                attributes={"sentry.op": "base.paginate.on_results"},
            ):
                results = on_results(cursor_result.results)
            # Skip None items as that generally isn't comformant with API
            # specs, and None often points to serialization failures.
            if isinstance(results, list):
                results = [item for item in results if item is not None]
        else:
            results = cursor_result.results

        response = response_cls(results, **response_kwargs)
        self.add_cursor_headers(request, response, cursor_result)
        return response

    def get_request_source(self, request: Request) -> QuerySource:
        """
        This is an estimate of query source. Treat it more like a good guess and
        don't write logic that depends on it. Used for monitoring only atm.
        """
        if is_frontend_request(request):
            return QuerySource.FRONTEND
        return QuerySource.API


class StatsArgsDict(TypedDict):
    start: datetime
    end: datetime
    rollup: int
    environment_ids: list[int]


class StatsMixin:
    def _parse_args(
        self,
        request: Request,
        environment_id: int | None = None,
        restrict_rollups: bool = True,
    ) -> StatsArgsDict:
        """
        Parse common stats parameters from the query string. This includes
        `since`, `until`, and `resolution`.

        :param boolean restrict_rollups: When False allows any rollup value to
        be specified. Be careful using this as this allows for fine grain
        rollups that may put strain on the system.
        """
        try:
            resolution_s = request.GET.get("resolution")
            if resolution_s:
                resolution = self._parse_resolution(resolution_s)
                if resolution < 0:
                    raise ValueError
                if restrict_rollups and resolution not in tsdb.backend.get_rollups():
                    raise ValueError
            else:
                resolution = None
        except ValueError:
            raise ParseError(detail="Invalid resolution")

        try:
            end_s = request.GET.get("until")
            if end_s:
                end = to_datetime(float(end_s))
            else:
                end = datetime.now(timezone.utc)
        except (ValueError, OverflowError):
            raise ParseError(detail="until must be a numeric timestamp.")

        try:
            start_s = request.GET.get("since")
            if start_s:
                start = to_datetime(float(start_s))
                assert start <= end
            else:
                start = end - timedelta(days=1, seconds=-1)
        except (ValueError, OverflowError):
            raise ParseError(detail="since must be a numeric timestamp")
        except AssertionError:
            raise ParseError(detail="start must be before or equal to end")

        if not resolution:
            resolution = tsdb.backend.get_optimal_rollup(start, end)

        return {
            "start": start,
            "end": end,
            "rollup": resolution,
            "environment_ids": cast("list[int]", environment_id and [environment_id]),
        }

    def _parse_resolution(self, value: str) -> int:
        if value.endswith("h"):
            return int(value[:-1]) * ONE_HOUR
        elif value.endswith("d"):
            return int(value[:-1]) * ONE_DAY
        elif value.endswith("m"):
            return int(value[:-1]) * ONE_MINUTE
        elif value.endswith("s"):
            return int(value[:-1])
        else:
            raise ValueError(value)


class ReleaseAnalyticsMixin:
    def track_set_commits_local(
        self, request: Request, organization_id: int, project_ids: list[int] | None = None
    ) -> None:
        try:
            analytics.record(
                ReleaseSetCommitsLocalEvent(
                    user_id=acting_user_id(request.user),
                    organization_id=organization_id,
                    project_ids=project_ids,
                    user_agent=request.META.get("HTTP_USER_AGENT", ""),
                )
            )
        except Exception as e:
            sentry_sdk.capture_exception(e)


class EndpointSiloLimit(SiloLimit):
    def __init__(self, modes: SiloMode | Iterable[SiloMode], internal: bool = False) -> None:
        if isinstance(modes, SiloMode):
            modes = [modes]
        self.modes = frozenset(modes)
        self.internal = internal

    def modify_endpoint_class(self, decorated_class: type[Endpoint]) -> type:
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
        return self.create_override(decorated_method)

    def handle_when_unavailable(
        self,
        original_method: Callable[..., Any],
        current_mode: SiloMode,
        available_modes: Iterable[SiloMode],
    ) -> Callable[..., Any]:
        def handle(obj: Any, request: Request, *args: Any, **kwargs: Any) -> HttpResponse:
            mode_str = ", ".join(str(m) for m in available_modes)
            message = (
                f"Received {request.method} request at {request.path!r} to server in "
                f"{current_mode} mode. This endpoint is available only in: {mode_str}"
            )
            if settings.FAIL_ON_UNAVAILABLE_API_CALL:
                raise self.AvailabilityError(message)
            else:
                logger.warning(message)
                return HttpResponse(status=status.HTTP_404_NOT_FOUND)

        return handle

    def __call__(self, decorated_obj: Any) -> Any:
        if isinstance(decorated_obj, type):
            if not issubclass(decorated_obj, Endpoint):
                raise ValueError("`@EndpointSiloLimit` can decorate only Endpoint subclasses")
            return self.modify_endpoint_class(decorated_obj)

        if callable(decorated_obj):
            return self.modify_endpoint_method(decorated_obj)

        raise TypeError("`@EndpointSiloLimit` must decorate a class or method")


class CellSiloEndpoint(EndpointSiloLimit):
    def __init__(
        self, internal: bool = False, cell_resolver: CellRequestResolver | None = None
    ) -> None:
        super().__init__(SiloMode.CELL, internal=internal)
        self.cell_resolver = cell_resolver


control_silo_endpoint = EndpointSiloLimit(SiloMode.CONTROL)
"""
Apply to endpoints that exist in CONTROL silo.
If a request is received and the application is not in CONTROL
mode 404s will be returned.
"""

internal_control_silo_endpoint = EndpointSiloLimit(SiloMode.CONTROL, internal=True)
"""
Apply to endpoints that exist in CONTROL silo that
should not be included in the frontend URL mapping
"""


def cell_silo_endpoint(
    decorated_obj: Any = None,
    *,
    cell_resolver: CellRequestResolver | None = None,
) -> Any:
    """
    Apply to endpoints that exist in Cell silo that are publicly accesible.

    By default, if a request is received and the application is not in CELL
    mode 404s will be returned.

    Optionally, a resolver class can be specified to allow Control Silo to
    dispatch a request to the correct cell, if possible.
    """
    limiter = CellSiloEndpoint(internal=False, cell_resolver=cell_resolver)
    if decorated_obj is not None:
        return limiter(decorated_obj)
    return limiter


def internal_cell_silo_endpoint(
    decorated_obj: Any = None,
    *,
    cell_resolver: CellRequestResolver | None = None,
) -> Any:
    """
    Apply to endpoints that exist in CELL silo that are internal only.
    Internal endpoints are not subject to URL pattern rules required
    for public endpoints in cells.

    Optionally, a resolver class can be specified to allow Control Silo to
    dispatch a request to the correct cell, if possible.
    """
    limiter = CellSiloEndpoint(internal=True, cell_resolver=cell_resolver)
    if decorated_obj is not None:
        return limiter(decorated_obj)
    return limiter


all_silo_endpoint = EndpointSiloLimit([SiloMode.CONTROL, SiloMode.CELL, SiloMode.MONOLITH])
"""
Apply to endpoints that are available in all silo modes.

This should be rarely used, but is relevant for resources like ROBOTS.txt.
"""

internal_all_silo_endpoint = EndpointSiloLimit(
    [SiloMode.CONTROL, SiloMode.CELL, SiloMode.MONOLITH], internal=True
)
"""
Apply to endpoints that exist in all silo modes that are internal only.
Internal endpoints are not subject to URL pattern rules required
for public endpoints in cells.

This should be rarely used.
"""
