from collections.abc import Mapping
from datetime import datetime
from typing import Any, cast
from unittest import mock
from unittest.mock import MagicMock

import sentry_sdk
from django.http import QueryDict, StreamingHttpResponse
from django.test import override_settings
from pytest import raises
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import ParseError
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import Scope

from sentry.api.api_owners import ApiOwner
from sentry.api.base import Endpoint, EndpointSiloLimit, StatsMixin
from sentry.api.exceptions import SuperuserRequired
from sentry.api.paginator import GenericOffsetPaginator
from sentry.api.permissions import SuperuserPermission
from sentry.api.serializers import Serializer, serialize
from sentry.auth import access
from sentry.auth.services.auth import AuthenticatedToken
from sentry.deletions.tasks.hybrid_cloud import schedule_hybrid_cloud_foreign_key_jobs
from sentry.models.apikey import ApiKey
from sentry.service_accounts.auth import SERVICE_ACCOUNT_TOKEN_KIND
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.silo.base import FunctionSiloLimit, SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.response import close_streaming_response, is_streaming_response
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode, create_test_cells
from sentry.types.cell import subdomain_is_locality
from sentry.utils.cursors import Cursor
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token


# Though it looks weird to have a method outside a class, this isn't a mistake but rather
# a mock for a method in Django REST Framework's `APIView` class
def reraise(self: Any, e: Exception) -> None:
    raise e


class DummyEndpoint(Endpoint):
    permission_classes: tuple[type[BasePermission], ...] = ()

    def get(self, request: Request) -> Response:
        return Response({"ok": True})


class ServiceAccountAuthentication(BaseAuthentication):
    def authenticate(self, request: Request) -> tuple[Any, AuthenticatedToken]:
        principal = ServiceAccountPrincipal(service_account_id=1, organization_id=1, name="sa")
        token = AuthenticatedToken(kind=SERVICE_ACCOUNT_TOKEN_KIND, entity_id=1, organization_id=1)
        return (principal, token)


class DummyUserOnlyEndpoint(DummyEndpoint):
    authentication_classes = (ServiceAccountAuthentication,)
    requires_user = True


class DummyCsrfProtectedEndpoint(DummyEndpoint):
    csrf_protect = True


class DummyDeclaredScopePermission(AllowAny):
    scope_map = {"GET": ("org:read",), "POST": ("project:write",)}


class DummySecondDeclaredScopePermission(AllowAny):
    scope_map = {"GET": ("team:read",)}


class DummyScopeCheckingEndpoint(Endpoint):
    permission_classes = (DummyDeclaredScopePermission, DummySecondDeclaredScopePermission)

    def get(self, request: Request) -> Response:
        request.access.has_scope("org:read")
        request.access.has_scope("team:read")
        request.access.has_scope("project:write")
        request.access.has_scope("project:write")
        return Response({"ok": True})


class DummySuperuserPermissionEndpoint(DummyEndpoint):
    permission_classes = (SuperuserPermission,)


class DummySuperuserOrAnyPermissionEndpoint(DummyEndpoint):
    permission_classes = (
        SuperuserPermission,
        AllowAny,
    )


class DummyErroringEndpoint(Endpoint):
    permission_classes = ()
    # `as_view` requires that any init args passed to it match attributes already on the
    # class, so even though they're really meant to be instance attributes, we have to
    # add them here as class attributes first
    error: Exception = NotImplementedError()
    handler_context_arg: Mapping[str, Any] | None = None
    scope_arg: Scope | None = None

    def get(self, request: Request) -> Response:
        raise self.error

    def handle_exception_with_details(
        self,
        request: Request,
        exc: Exception,
        handler_context: Mapping[str, Any] | None = None,
        scope: Scope | None = None,
    ) -> Response:
        return super().handle_exception_with_details(
            request, exc, self.handler_context_arg, self.scope_arg
        )


def _current_owner_tag() -> str | None:
    return sentry_sdk.get_current_scope()._tags.get("endpoint_owner")


class DummyOwnerTagInnerEndpoint(Endpoint):
    owner = ApiOwner.ISSUES
    permission_classes = ()
    seen_owner_tags: list[str | None] = []

    def get(self, request: Request) -> Response:
        self.seen_owner_tags.append(_current_owner_tag())
        return Response(status=200)


class DummyOwnerTagOuterEndpoint(Endpoint):
    owner = ApiOwner.ALERTS_MONITORS
    permission_classes = ()
    seen_owner_tags: list[str | None] = []

    def get(self, request: Request) -> Response:
        self.seen_owner_tags.append(_current_owner_tag())
        DummyOwnerTagInnerEndpoint.as_view(seen_owner_tags=self.seen_owner_tags)(request._request)
        self.seen_owner_tags.append(_current_owner_tag())
        return Response(status=200)


class DummyPaginationEndpoint(Endpoint):
    permission_classes = ()

    def get(self, request: Request) -> Response:
        values = [x for x in range(0, 100)]

        def data_fn(offset: int, limit: int) -> list[int]:
            page_offset = offset * limit
            return values[page_offset : page_offset + limit]

        return self.paginate(
            request=request,
            paginator=GenericOffsetPaginator(data_fn),
            on_results=lambda results: results,
        )


class DummyPaginationStreamingEndpoint(Endpoint):
    permission_classes = ()

    def get(self, request: Request) -> Response:
        values = [x for x in range(0, 100)]

        def data_fn(offset: int, limit: int) -> list[int]:
            page_offset = offset * limit
            return values[page_offset : page_offset + limit]

        return self.paginate(
            request=request,
            paginator=GenericOffsetPaginator(data_fn),
            on_results=lambda results: iter(results),
            response_cls=cast(type[Response], StreamingHttpResponse),
            response_kwargs={"content_type": "application/json"},
        )


class SometimesFailingSerializer(Serializer):
    def serialize(
        self, obj: int, attrs: Mapping[Any, Any], user: Any, **kwargs: Any
    ) -> Mapping[str, Any]:
        if obj % 2:
            raise Exception
        return {"id": obj}


class DummyPaginationFailingSerializerEndpoint(Endpoint):
    permission_classes = ()

    def get(self, request: Request) -> Response:
        values = [x for x in range(0, 10)]

        def data_fn(offset: int, limit: int) -> list[int]:
            page_offset = offset * limit
            return values[page_offset : page_offset + limit]

        return self.paginate(
            request=request,
            paginator=GenericOffsetPaginator(data_fn),
            on_results=lambda results: serialize(
                results, request.user, SometimesFailingSerializer()
            ),
        )


_dummy_endpoint = DummyEndpoint.as_view()
_dummy_scope_checking_endpoint = DummyScopeCheckingEndpoint.as_view()
_dummy_streaming_endpoint = DummyPaginationStreamingEndpoint.as_view()


@all_silo_test
class EndpointTest(APITestCase):
    @mock.patch("sentry.api.base.metrics.incr")
    def test_requires_user_rejects_service_account(self, mock_incr: MagicMock) -> None:
        response = DummyUserOnlyEndpoint.as_view()(self.make_request(method="GET"))
        assert response.status_code == 403
        assert response.data["detail"]["code"] == "user-required"
        mock_incr.assert_any_call("api.user_required", tags={"endpoint": "DummyUserOnlyEndpoint"})

    def test_requires_user_allows_user(self) -> None:
        class Endpoint(DummyEndpoint):
            requires_user = True

        request = self.make_request(user=self.user, method="GET")
        assert Endpoint.as_view()(request).status_code == 200

    def test_csrf_protection_defaults_to_disabled(self) -> None:
        assert DummyEndpoint.as_view().csrf_exempt is True

    def test_csrf_protection_can_be_enabled(self) -> None:
        assert DummyCsrfProtectedEndpoint.as_view().csrf_exempt is False

    @mock.patch("sentry.auth.scope_declaration.new_scope")
    @mock.patch("sentry.auth.scope_declaration.capture_message")
    @mock.patch("sentry.auth.scope_declaration.logger.warning")
    def test_warns_once_for_undeclared_scope(
        self, warning: MagicMock, capture_message: MagicMock, new_scope: MagicMock
    ) -> None:
        request = self.make_request(method="GET")

        with override_options({"api.permission-scope-audit.enabled": True}):
            response = _dummy_scope_checking_endpoint(request)

        assert response.status_code == 200
        warning.assert_called_once_with(
            "api.permission_scope.undeclared",
            extra={
                "endpoint": "tests.sentry.api.test_base.DummyScopeCheckingEndpoint",
                "method": "GET",
                "scope": "project:write",
                "declared_scopes": ["org:read", "team:read"],
                "permission_classes": (
                    "tests.sentry.api.test_base.DummyDeclaredScopePermission",
                    "tests.sentry.api.test_base.DummySecondDeclaredScopePermission",
                ),
            },
        )
        capture_message.assert_called_once_with("api.permission_scope.undeclared", level="warning")
        event_scope = new_scope.return_value.__enter__.return_value
        assert event_scope.fingerprint == [
            "api.permission_scope.undeclared",
            "tests.sentry.api.test_base.DummyScopeCheckingEndpoint",
            "GET",
            "project:write",
        ]
        event_scope.set_context.assert_called_once_with(
            "permission_scope",
            {
                "endpoint": "tests.sentry.api.test_base.DummyScopeCheckingEndpoint",
                "method": "GET",
                "scope": "project:write",
                "declared_scopes": ["org:read", "team:read"],
                "permission_classes": (
                    "tests.sentry.api.test_base.DummyDeclaredScopePermission",
                    "tests.sentry.api.test_base.DummySecondDeclaredScopePermission",
                ),
            },
        )

        warning.reset_mock()
        capture_message.reset_mock()
        access.DEFAULT.has_scope("org:admin")
        warning.assert_not_called()
        capture_message.assert_not_called()

        with override_options({"api.permission-scope-audit.enabled": True}):
            second_response = _dummy_scope_checking_endpoint(self.make_request(method="GET"))

        assert second_response.status_code == 200
        warning.assert_called_once()
        capture_message.assert_called_once()
        assert new_scope.call_count == 2

    @mock.patch("sentry.auth.scope_declaration.capture_message")
    @mock.patch("sentry.auth.scope_declaration.logger.warning")
    def test_scope_declaration_audit_is_disabled_by_default(
        self, warning: MagicMock, capture_message: MagicMock
    ) -> None:
        response = _dummy_scope_checking_endpoint(self.make_request(method="GET"))

        assert response.status_code == 200
        warning.assert_not_called()
        capture_message.assert_not_called()

    def test_basic_cors(self) -> None:
        org = self.create_organization()
        with assume_test_silo_mode(SiloMode.CONTROL):
            apikey = ApiKey.objects.create(organization_id=org.id, allowed_origins="*")

        request = self.make_request(method="GET")
        request.META["HTTP_ORIGIN"] = "http://example.com"
        request.META["HTTP_AUTHORIZATION"] = self.create_basic_auth_header(apikey.key)

        response = _dummy_endpoint(request)
        response.render()

        assert response.status_code == 200, response.content

        assert response["Access-Control-Allow-Origin"] == "http://example.com"
        assert response["Access-Control-Allow-Headers"] == (
            "X-Sentry-Auth, X-Requested-With, Origin, Accept, "
            "Content-Type, Authentication, Authorization, Content-Encoding, "
            "sentry-trace, baggage, X-CSRFToken, Idempotency-Key"
        )
        assert response["Access-Control-Expose-Headers"] == (
            "X-Sentry-Error, X-Sentry-Direct-Hit, X-Hits, X-Max-Hits, Endpoint, Retry-After, Link"
        )
        assert response["Access-Control-Allow-Methods"] == "GET, HEAD, OPTIONS"
        assert "Access-Control-Allow-Credentials" not in response

    @override_settings(SENTRY_BASE_HOSTNAME="example.com")
    def test_allow_credentials_subdomain(self) -> None:
        org = self.create_organization()
        with assume_test_silo_mode(SiloMode.CONTROL):
            apikey = ApiKey.objects.create(organization_id=org.id, allowed_origins="*")

        request = self.make_request(method="GET")
        # Origin is a subdomain of base-hostname, and is cors allowed
        request.META["HTTP_ORIGIN"] = "http://acme.example.com"
        request.META["HTTP_AUTHORIZATION"] = self.create_basic_auth_header(apikey.key)

        response = _dummy_endpoint(request)
        response.render()

        assert response.status_code == 200, response.content
        assert response["Access-Control-Allow-Origin"] == "http://acme.example.com"
        assert response["Access-Control-Allow-Headers"] == (
            "X-Sentry-Auth, X-Requested-With, Origin, Accept, "
            "Content-Type, Authentication, Authorization, Content-Encoding, "
            "sentry-trace, baggage, X-CSRFToken, Idempotency-Key"
        )
        assert response["Access-Control-Expose-Headers"] == (
            "X-Sentry-Error, X-Sentry-Direct-Hit, X-Hits, X-Max-Hits, Endpoint, Retry-After, Link"
        )
        assert response["Access-Control-Allow-Methods"] == "GET, HEAD, OPTIONS"
        assert response["Access-Control-Allow-Credentials"] == "true"

    @override_settings(SENTRY_BASE_HOSTNAME="example.com")
    def test_allow_credentials_root_domain(self) -> None:
        org = self.create_organization()
        with assume_test_silo_mode(SiloMode.CONTROL):
            apikey = ApiKey.objects.create(organization_id=org.id, allowed_origins="*")

        request = self.make_request(method="GET")
        # Origin is base-hostname, and is cors allowed
        request.META["HTTP_ORIGIN"] = "http://example.com"
        request.META["HTTP_AUTHORIZATION"] = self.create_basic_auth_header(apikey.key)

        response = _dummy_endpoint(request)
        response.render()

        assert response.status_code == 200, response.content
        assert response["Access-Control-Allow-Origin"] == "http://example.com"
        assert response["Access-Control-Allow-Headers"] == (
            "X-Sentry-Auth, X-Requested-With, Origin, Accept, "
            "Content-Type, Authentication, Authorization, Content-Encoding, "
            "sentry-trace, baggage, X-CSRFToken, Idempotency-Key"
        )
        assert response["Access-Control-Expose-Headers"] == (
            "X-Sentry-Error, X-Sentry-Direct-Hit, X-Hits, X-Max-Hits, Endpoint, Retry-After, Link"
        )
        assert response["Access-Control-Allow-Methods"] == "GET, HEAD, OPTIONS"
        assert response["Access-Control-Allow-Credentials"] == "true"

    @override_settings(SENTRY_BASE_HOSTNAME="example.com")
    @override_settings(ALLOWED_CREDENTIAL_ORIGINS=["http://docs.example.org"])
    def test_allow_credentials_allowed_domain(self) -> None:
        org = self.create_organization()
        with assume_test_silo_mode(SiloMode.CONTROL):
            apikey = ApiKey.objects.create(organization_id=org.id, allowed_origins="*")

        request = self.make_request(method="GET")
        # Origin is an allowed domain
        request.META["HTTP_ORIGIN"] = "http://docs.example.org"
        request.META["HTTP_AUTHORIZATION"] = self.create_basic_auth_header(apikey.key)

        response = _dummy_endpoint(request)
        response.render()

        assert response.status_code == 200, response.content
        assert response["Access-Control-Allow-Origin"] == "http://docs.example.org"
        assert response["Access-Control-Allow-Headers"] == (
            "X-Sentry-Auth, X-Requested-With, Origin, Accept, "
            "Content-Type, Authentication, Authorization, Content-Encoding, "
            "sentry-trace, baggage, X-CSRFToken, Idempotency-Key"
        )
        assert response["Access-Control-Expose-Headers"] == (
            "X-Sentry-Error, X-Sentry-Direct-Hit, X-Hits, X-Max-Hits, Endpoint, Retry-After, Link"
        )
        assert response["Access-Control-Allow-Methods"] == "GET, HEAD, OPTIONS"
        assert response["Access-Control-Allow-Credentials"] == "true"

    @override_settings(SENTRY_BASE_HOSTNAME="acme.com")
    def test_allow_credentials_incorrect(self) -> None:
        org = self.create_organization()
        with assume_test_silo_mode(SiloMode.CONTROL):
            apikey = ApiKey.objects.create(organization_id=org.id, allowed_origins="*")

        for http_origin in ["http://acme.example.com", "http://fakeacme.com"]:
            request = self.make_request(method="GET")
            request.META["HTTP_ORIGIN"] = http_origin
            request.META["HTTP_AUTHORIZATION"] = self.create_basic_auth_header(apikey.key)

            response = _dummy_endpoint(request)
            response.render()
            assert "Access-Control-Allow-Credentials" not in response

    @override_settings(SENTRY_BASE_HOSTNAME="acme.com")
    def test_disallow_credentials_when_two_origins(self) -> None:
        org = self.create_organization()
        with assume_test_silo_mode(SiloMode.CONTROL):
            apikey = ApiKey.objects.create(organization_id=org.id, allowed_origins="*")

        request = self.make_request(method="GET")
        request.META["HTTP_ORIGIN"] = "http://evil.com, http://acme.com"
        request.META["HTTP_AUTHORIZATION"] = self.create_basic_auth_header(apikey.key)

        response = _dummy_endpoint(request)
        response.render()
        assert "Access-Control-Allow-Credentials" not in response

    def _nested_subdomain_response(self) -> Response:
        org = self.create_organization()
        with assume_test_silo_mode(SiloMode.CONTROL):
            apikey = ApiKey.objects.create(organization_id=org.id, allowed_origins="*")

        request = self.make_request(method="GET")
        request.META["HTTP_ORIGIN"] = "http://foo.bar.example.com"
        request.META["HTTP_AUTHORIZATION"] = self.create_basic_auth_header(apikey.key)

        response = _dummy_endpoint(request)
        response.render()
        return response

    @override_settings(SENTRY_BASE_HOSTNAME="example.com")
    @mock.patch("sentry.api.base.logger.info")
    def test_credentials_denied_dry_run(self, log: MagicMock) -> None:
        response = self._nested_subdomain_response()
        assert response["Access-Control-Allow-Credentials"] == "true"
        log.assert_called_once_with(
            "api.cors.credentials_denied",
            extra={"origin": "http://foo.bar.example.com", "path": "/", "enforced": False},
        )

    @override_settings(SENTRY_BASE_HOSTNAME="example.com")
    @override_options({"api.cors.enforce-credentialed-origins": True})
    @mock.patch("sentry.api.base.logger.info")
    def test_credentials_denied_enforced(self, log: MagicMock) -> None:
        response = self._nested_subdomain_response()
        assert "Access-Control-Allow-Credentials" not in response
        assert log.call_args.kwargs["extra"]["enforced"] is True

    def test_invalid_cors_without_auth(self) -> None:
        request = self.make_request(method="GET")
        request.META["HTTP_ORIGIN"] = "http://example.com"

        with self.settings(SENTRY_ALLOW_ORIGIN="https://sentry.io"):
            response = _dummy_endpoint(request)
            response.render()

        assert response.status_code == 400, response.content

    def test_valid_cors_without_auth(self) -> None:
        request = self.make_request(method="GET")
        request.META["HTTP_ORIGIN"] = "http://example.com"

        with self.settings(SENTRY_ALLOW_ORIGIN="*"):
            response = _dummy_endpoint(request)
            response.render()

        assert response.status_code == 200, response.content
        assert response["Access-Control-Allow-Origin"] == "http://example.com"

    # XXX(dcramer): The default setting needs to allow requests to work or it will be a regression
    def test_cors_not_configured_is_valid(self) -> None:
        request = self.make_request(method="GET")
        request.META["HTTP_ORIGIN"] = "http://example.com"

        with self.settings(SENTRY_ALLOW_ORIGIN=None):
            response = _dummy_endpoint(request)
            response.render()

        assert response.status_code == 200, response.content
        assert response["Access-Control-Allow-Origin"] == "http://example.com"
        assert response["Access-Control-Allow-Headers"] == (
            "X-Sentry-Auth, X-Requested-With, Origin, Accept, "
            "Content-Type, Authentication, Authorization, Content-Encoding, "
            "sentry-trace, baggage, X-CSRFToken, Idempotency-Key"
        )
        assert response["Access-Control-Expose-Headers"] == (
            "X-Sentry-Error, X-Sentry-Direct-Hit, X-Hits, X-Max-Hits, Endpoint, Retry-After, Link"
        )
        assert response["Access-Control-Allow-Methods"] == "GET, HEAD, OPTIONS"

    def test_update_token_access_record_is_called(self) -> None:
        token_str = generate_token(self.organization.slug, "")
        token_hashed = hash_token(token_str)
        token = self.create_org_auth_token(
            name="org-auth-token",
            token_hashed=token_hashed,
            organization_id=self.organization.id,
            token_last_characters="xyz",
            scope_list=["org:ci"],
            date_last_used=None,
        )
        assert token.date_last_used is None

        with outbox_runner():
            request = self.make_request(method="GET")
            request.META["HTTP_AUTHORIZATION"] = f"Bearer {token_str}"
            _dummy_endpoint(request=request)

        with self.tasks(), assume_test_silo_mode(SiloMode.CELL):
            schedule_hybrid_cloud_foreign_key_jobs()

        token.refresh_from_db()
        assert isinstance(token.date_last_used, datetime)

    @mock.patch("sentry.api.base.Endpoint.convert_args")
    def test_method_not_allowed(self, mock_convert_args: MagicMock) -> None:
        request = self.make_request(method="POST")
        # Run this particular test in monolith mode to prevent RPC interactions
        with assume_test_silo_mode(SiloMode.MONOLITH):
            response = _dummy_endpoint(request)
            response.render()

        assert response.status_code == 405, response.content

        # did not try to convert args
        assert not mock_convert_args.info.called


class EndpointHandleExceptionTest(APITestCase):
    @mock.patch("rest_framework.views.APIView.handle_exception", return_value=Response(status=500))
    def test_handle_exception_when_super_returns_response(
        self, mock_super_handle_exception: MagicMock
    ) -> None:
        mock_endpoint = DummyErroringEndpoint.as_view(error=Exception("nope"))
        response = mock_endpoint(self.make_request(method="GET"))

        # The endpoint should pass along the response generated by `APIView.handle_exception_with_details`
        assert response == mock_super_handle_exception.return_value

    @mock.patch("rest_framework.views.APIView.handle_exception", reraise)
    @mock.patch("sentry.api.base.capture_exception", return_value="1231201211212012")
    def test_handle_exception_when_super_reraises(
        self,
        mock_capture_exception: MagicMock,
    ) -> None:
        handler_context = {"api_request_URL": "http://dogs.are.great/"}
        scope = Scope()
        tags = {"maisey": "silly", "charlie": "goofy"}
        for tag, value in tags.items():
            scope.set_tag(tag, value)

        cases = [
            # The first half of each tuple is what's passed to `handle_exception`, and the second
            # half is what we expect in the scope passed to `capture_exception`
            (None, None, {}, {}),
            (handler_context, None, {"Request Handler Data": handler_context}, {}),
            (None, scope, {}, tags),
            (
                handler_context,
                scope,
                {"Request Handler Data": handler_context},
                tags,
            ),
        ]

        for handler_context_arg, scope_arg, expected_scope_contexts, expected_scope_tags in cases:
            handler_error = Exception("nope")
            mock_endpoint = DummyErroringEndpoint.as_view(
                error=handler_error,
                handler_context_arg=handler_context_arg,
                scope_arg=scope_arg,
            )

            with mock.patch("sys.stderr.write") as mock_stderr_write:
                response = mock_endpoint(self.make_request(method="GET"))

                assert response.status_code == 500
                assert response.data == {
                    "detail": "Something went wrong on our end. Try again in a few minutes.",
                    "errorId": "1231201211212012",
                }
                assert response.exception is True

                (((s,), _),) = mock_stderr_write.call_args_list
                assert s.splitlines()[-1] == "Exception: nope"

                capture_exception_handler_context_arg = mock_capture_exception.call_args.args[0]
                capture_exception_scope_kwarg = mock_capture_exception.call_args.kwargs.get("scope")

                assert capture_exception_handler_context_arg == handler_error
                assert isinstance(capture_exception_scope_kwarg, Scope)
                assert capture_exception_scope_kwarg._contexts == expected_scope_contexts
                assert capture_exception_scope_kwarg._tags == expected_scope_tags


class EndpointOwnerTagTest(APITestCase):
    def test_tag_is_scoped_to_dispatch(self) -> None:
        seen: list[str | None] = []
        view = DummyOwnerTagInnerEndpoint.as_view(seen_owner_tags=seen)

        view(self.make_request(method="GET"))

        assert seen == [ApiOwner.ISSUES.value]
        assert _current_owner_tag() is None
        assert "endpoint_owner" not in sentry_sdk.get_isolation_scope()._tags

    def test_nested_dispatch_restores_outer_owner(self) -> None:
        seen: list[str | None] = []
        view = DummyOwnerTagOuterEndpoint.as_view(seen_owner_tags=seen)

        view(self.make_request(method="GET"))

        assert seen == [
            ApiOwner.ALERTS_MONITORS.value,
            ApiOwner.ISSUES.value,
            ApiOwner.ALERTS_MONITORS.value,
        ]
        assert _current_owner_tag() is None

    @mock.patch("rest_framework.views.APIView.handle_exception", reraise)
    @mock.patch("sys.stderr.write")
    def test_tag_applies_to_captured_endpoint_errors(self, _mock_stderr: MagicMock) -> None:
        seen: list[str | None] = []
        view = DummyErroringEndpoint.as_view(error=Exception("nope"))

        with mock.patch(
            "sentry.api.base.capture_exception",
            side_effect=lambda *args, **kwargs: seen.append(_current_owner_tag()),
        ):
            response = view(self.make_request(method="GET"))

        assert response.status_code == 500
        assert seen == [ApiOwner.UNOWNED.value]
        assert _current_owner_tag() is None


class CursorGenerationTest(APITestCase):
    def test_serializes_params(self) -> None:
        request = self.make_request(method="GET", path="/api/0/organizations/")
        request.GET = QueryDict("member=1&cursor=foo")
        endpoint = Endpoint()
        result = endpoint.build_cursor_link(
            request, "next", Cursor.from_string("1492107369532:0:0")
        )

        assert result == (
            "<http://testserver/api/0/organizations/?member=1&cursor=1492107369532:0:0>;"
            ' rel="next"; results="false"; cursor="1492107369532:0:0"'
        )

    def test_preserves_ssl_proto(self) -> None:
        request = self.make_request(method="GET", path="/api/0/organizations/", secure_scheme=True)
        request.GET = QueryDict("member=1&cursor=foo")
        endpoint = Endpoint()
        with override_options({"system.url-prefix": "https://testserver"}):
            result = endpoint.build_cursor_link(
                request, "next", Cursor.from_string("1492107369532:0:0")
            )

        assert result == (
            "<https://testserver/api/0/organizations/?member=1&cursor=1492107369532:0:0>;"
            ' rel="next"; results="false"; cursor="1492107369532:0:0"'
        )

    def test_handles_customer_domains(self) -> None:
        request = self.make_request(
            method="GET", path="/api/0/organizations/", secure_scheme=True, subdomain="bebe"
        )
        request.GET = QueryDict("member=1&cursor=foo")
        endpoint = Endpoint()
        with (
            override_options({"system.url-prefix": "https://testserver"}),
            override_settings(SENTRY_ORGANIZATION_URL_TEMPLATE="https://{hostname}"),
        ):
            result = endpoint.build_cursor_link(
                request, "next", Cursor.from_string("1492107369532:0:0")
            )

        assert result == (
            "<https://bebe.testserver/api/0/organizations/?member=1&cursor=1492107369532:0:0>;"
            ' rel="next"; results="false"; cursor="1492107369532:0:0"'
        )

    def test_unicode_path(self) -> None:
        request = self.make_request(method="GET", path="/api/0/organizations/üuuuu/")
        endpoint = Endpoint()
        result = endpoint.build_cursor_link(
            request, "next", Cursor.from_string("1492107369532:0:0")
        )

        assert result == (
            "<http://testserver/api/0/organizations/%C3%BCuuuu/?&cursor=1492107369532:0:0>;"
            ' rel="next"; results="false"; cursor="1492107369532:0:0"'
        )

    def test_encodes_url(self) -> None:
        endpoint = Endpoint()
        request = self.make_request(method="GET", path="/foo/bar/lol:what/")

        result = endpoint.build_cursor_link(request, "next", cursor=Cursor(0, 0, 0))
        assert (
            result
            == '<http://testserver/foo/bar/lol%3Awhat/?&cursor=0:0:0>; rel="next"; results="false"; cursor="0:0:0"'
        )


class PaginateTest(APITestCase):
    view = staticmethod(DummyPaginationEndpoint().as_view())

    def test_success(self) -> None:
        response = self.view(self.make_request())
        assert response.status_code == 200, response.content
        assert (
            response["Link"]
            == '<http://testserver/?&cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1", <http://testserver/?&cursor=0:100:0>; rel="next"; results="false"; cursor="0:100:0"'
        )

    def test_invalid_cursor(self) -> None:
        request = self.make_request(GET={"cursor": "no:no:no"})
        response = self.view(request)
        assert response.status_code == 400

    def test_negative_cursor(self) -> None:
        request = self.make_request(GET={"cursor": "0:-1:0"})
        response = self.view(request)
        assert response.status_code == 400

    def test_non_int_per_page(self) -> None:
        request = self.make_request(GET={"per_page": "nope"})
        response = self.view(request)
        assert response.status_code == 400

    def test_per_page_too_low(self) -> None:
        request = self.make_request(GET={"per_page": "0"})
        response = self.view(request)
        assert response.status_code == 400

    def test_per_page_too_high(self) -> None:
        request = self.make_request(GET={"per_page": "101"})
        response = self.view(request)
        assert response.status_code == 400

    def test_on_results_removes_failed_items(self) -> None:
        view = DummyPaginationFailingSerializerEndpoint.as_view()
        response = view(self.make_request())
        assert response.status_code == 200, response.content
        assert response.data == [{"id": 0}, {"id": 2}, {"id": 4}, {"id": 6}, {"id": 8}]

    def test_custom_response_type(self) -> None:
        response = _dummy_streaming_endpoint(self.make_request())
        assert response.status_code == 200
        assert is_streaming_response(response)
        assert response.has_header("content-type")
        close_streaming_response(response)


@all_silo_test(cells=create_test_cells("us", "eu"))
class CustomerDomainTest(APITestCase):
    def test_resolve_region(self) -> None:
        def request_with_subdomain(subdomain: str) -> bool:
            request = self.make_request(method="GET")
            request.subdomain = subdomain
            return subdomain_is_locality(request)

        assert request_with_subdomain("us")
        assert request_with_subdomain("eu")
        assert not request_with_subdomain("sentry")


class EndpointSiloLimitTest(APITestCase):
    def _test_active_on(
        self, endpoint_mode: SiloMode, active_mode: SiloMode, expect_to_be_active: bool
    ) -> None:
        @EndpointSiloLimit(endpoint_mode)
        class DecoratedEndpoint(DummyEndpoint):
            pass

        class EndpointWithDecoratedMethod(DummyEndpoint):
            @EndpointSiloLimit(endpoint_mode)
            def get(self, request: Request) -> Response:
                return super().get(request)

        with override_settings(SILO_MODE=active_mode):
            request = self.make_request(method="GET")

            for endpoint_class in (DecoratedEndpoint, EndpointWithDecoratedMethod):
                view = endpoint_class.as_view()
                with override_settings(FAIL_ON_UNAVAILABLE_API_CALL=False):
                    response = view(request)
                    assert response.status_code == (200 if expect_to_be_active else 404)

            if not expect_to_be_active:
                with override_settings(FAIL_ON_UNAVAILABLE_API_CALL=True):
                    with raises(EndpointSiloLimit.AvailabilityError):
                        DecoratedEndpoint.as_view()(request)
                    # TODO: Make work with EndpointWithDecoratedMethod

    def test_with_active_mode(self) -> None:
        self._test_active_on(SiloMode.CELL, SiloMode.CELL, True)
        self._test_active_on(SiloMode.CONTROL, SiloMode.CONTROL, True)

    def test_with_inactive_mode(self) -> None:
        self._test_active_on(SiloMode.CELL, SiloMode.CONTROL, False)
        self._test_active_on(SiloMode.CONTROL, SiloMode.CELL, False)

    def test_with_monolith_mode(self) -> None:
        self._test_active_on(SiloMode.CELL, SiloMode.MONOLITH, True)
        self._test_active_on(SiloMode.CONTROL, SiloMode.MONOLITH, True)

    def test_internal_option(self) -> None:
        decorator = EndpointSiloLimit(SiloMode.CELL)
        assert decorator.modes == frozenset([SiloMode.CELL])
        assert not decorator.internal

        decorator = EndpointSiloLimit(SiloMode.CELL, internal=True)
        assert decorator.modes == frozenset([SiloMode.CELL])
        assert decorator.internal

        decorator = EndpointSiloLimit([SiloMode.CELL, SiloMode.CONTROL], internal=True)
        assert decorator.modes == frozenset([SiloMode.CELL, SiloMode.CONTROL])
        assert decorator.internal


class FunctionSiloLimitTest(APITestCase):
    def _test_active_on(
        self, endpoint_mode: SiloMode, active_mode: SiloMode, expect_to_be_active: bool
    ) -> None:
        @FunctionSiloLimit(endpoint_mode)
        def decorated_function() -> None:
            pass

        with override_settings(SILO_MODE=active_mode):
            if expect_to_be_active:
                decorated_function()
            else:
                with raises(FunctionSiloLimit.AvailabilityError):
                    decorated_function()

    def test_with_active_mode(self) -> None:
        self._test_active_on(SiloMode.CELL, SiloMode.CELL, True)
        self._test_active_on(SiloMode.CONTROL, SiloMode.CONTROL, True)

    def test_with_inactive_mode(self) -> None:
        self._test_active_on(SiloMode.CELL, SiloMode.CONTROL, False)
        self._test_active_on(SiloMode.CONTROL, SiloMode.CELL, False)

    def test_with_monolith_mode(self) -> None:
        self._test_active_on(SiloMode.CELL, SiloMode.MONOLITH, True)
        self._test_active_on(SiloMode.CONTROL, SiloMode.MONOLITH, True)


class SuperuserPermissionTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.request = self.make_request(user=self.user, method="GET")
        self.superuser_permission_view = DummySuperuserPermissionEndpoint().as_view()
        self.superuser_or_any_permission_view = DummySuperuserOrAnyPermissionEndpoint().as_view()

    def test_superuser_exception_raised(self) -> None:
        response = self.superuser_permission_view(self.request)
        response_detail = response.data["detail"]

        assert response.status_code == SuperuserRequired.status_code
        assert response_detail["code"] == SuperuserRequired.code
        assert response_detail["message"] == SuperuserRequired.message

    @mock.patch("sentry.api.permissions.is_active_superuser", return_value=True)
    def test_superuser_or_any_no_exception_raised(
        self, mock_is_active_superuser: MagicMock
    ) -> None:
        response = self.superuser_or_any_permission_view(self.request)

        assert response.status_code == 200, response.content


class RequestAccessTest(APITestCase):
    """Tests for ensuring request.access is properly set before being accessed."""

    def setUp(self) -> None:
        super().setUp()
        self.org = self.create_organization()
        self.user = self.create_user()
        self.create_member(user=self.user, organization=self.org)
        self.request = self.make_request(user=self.user, method="GET")

    def test_access_property_set_before_convert_args(self) -> None:
        """Test that request.access is available during convert_args"""

        class AccessUsingEndpoint(Endpoint):
            permission_classes = ()

            def convert_args(
                self, request: Request, *args: Any, **kwargs: Any
            ) -> tuple[tuple[Any, ...], dict[str, Any]]:
                # This should not raise an AttributeError
                assert request.access is not None
                return (args, kwargs)

            def get(self, request: Request) -> Response:
                return Response({"ok": True})

        response = AccessUsingEndpoint.as_view()(self.request)
        assert response.status_code == 200
        assert response.data == {"ok": True}


class StatsMixinParseArgsTest(APITestCase):
    def _make_request(self, params: dict[str, str]) -> MagicMock:
        request = MagicMock()
        request.GET = QueryDict(mutable=True)
        request.GET.update(params)
        return request

    def test_invalid_timestamp_params(self) -> None:
        mixin = StatsMixin()
        with raises(ParseError, match="until must be a numeric timestamp"):
            mixin._parse_args(self._make_request({"until": "not_a_number"}))
        with raises(ParseError, match="since must be a numeric timestamp"):
            mixin._parse_args(self._make_request({"since": "not_a_number"}))

    def test_negative_resolution(self) -> None:
        mixin = StatsMixin()
        request = self._make_request({"resolution": "-1s"})
        with raises(ParseError, match="Invalid resolution"):
            mixin._parse_args(request)
        with raises(ParseError, match="Invalid resolution"):
            mixin._parse_args(request, restrict_rollups=False)

    def test_overflow_timestamp_params(self) -> None:
        mixin = StatsMixin()
        huge = "9" * 30
        with raises(ParseError, match="until must be a numeric timestamp"):
            mixin._parse_args(self._make_request({"until": huge}))
        with raises(ParseError, match="since must be a numeric timestamp"):
            mixin._parse_args(self._make_request({"since": huge}))
