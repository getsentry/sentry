import pytest
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.base import SessionBase
from django.http import HttpRequest, QueryDict
from django.urls import reverse
from rest_framework.response import Response

from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import assume_test_silo_mode
from sentry.web.frontend.base import BaseView, ViewSiloLimit


class ViewSiloLimitTest(APITestCase):
    def _test_active_on(
        self, endpoint_mode: SiloMode, active_mode: SiloMode, expect_to_be_active: bool
    ) -> None:
        @ViewSiloLimit([endpoint_mode])
        def view_func(request: HttpRequest) -> None:
            pass

        @ViewSiloLimit([endpoint_mode])
        class DummyView(BaseView):
            def get(self, request: HttpRequest, *args: object, **kwargs: object) -> Response:
                return Response("dummy-view", 200)

        view_class_func = DummyView.as_view()
        with assume_test_silo_mode(active_mode):
            request = self.make_request(method="GET", path="/dummy/")
            setattr(request, "subdomain", "acme")

            if expect_to_be_active:
                view_func(request)
                view_class_func(request)
            else:
                with pytest.raises(ViewSiloLimit.AvailabilityError):
                    view_func(request)
                with pytest.raises(ViewSiloLimit.AvailabilityError):
                    view_class_func(request)

    def test_with_active_mode(self) -> None:
        self._test_active_on(SiloMode.CELL, SiloMode.CELL, True)
        self._test_active_on(SiloMode.CONTROL, SiloMode.CONTROL, True)

    def test_with_inactive_mode(self) -> None:
        self._test_active_on(SiloMode.CELL, SiloMode.CONTROL, False)
        self._test_active_on(SiloMode.CONTROL, SiloMode.CELL, False)

    def test_with_monolith_mode(self) -> None:
        self._test_active_on(SiloMode.CELL, SiloMode.MONOLITH, True)
        self._test_active_on(SiloMode.CONTROL, SiloMode.MONOLITH, True)

    def test_sets_silo_limit_on_function(self) -> None:
        @ViewSiloLimit([SiloMode.CONTROL])
        def view_func(request: HttpRequest) -> None:
            pass

        assert view_func.silo_limit, "Should have silo_limit set"
        assert view_func.silo_limit.modes, "Should have silo_limit.modes set"
        assert not view_func.silo_limit.internal, "Not internal by default"

    def test_internal_attribute(self) -> None:
        @ViewSiloLimit([SiloMode.CELL], internal=True)
        def view_func(request: HttpRequest) -> None:
            pass

        assert view_func.silo_limit, "Should have silo_limit set"
        assert view_func.silo_limit.modes, "Should have silo_limit.modes set"
        assert len(view_func.silo_limit.modes) == 1
        assert SiloMode.CELL in view_func.silo_limit.modes
        assert view_func.silo_limit.internal, "Should be marked as internal"


class HandleAuthRequiredTest(APITestCase):
    def _make_request(self, path: str) -> HttpRequest:
        request = HttpRequest()
        request.method = "GET"
        request.path = path
        request.META["QUERY_STRING"] = ""
        request.GET = QueryDict("")
        request.session = SessionBase()
        request.user = AnonymousUser()
        return request

    def test_pending_2fa_survives_incidental_auth_required_request(self) -> None:
        # Regression test for #136208: while the passkey prompt is open, a
        # client probing /.well-known/webauthn lands on an auth-required
        # catch-all page. That must not delete the pending 2FA state (or
        # replace the post-login destination with the probed path).
        request = self._make_request("/.well-known/webauthn/")
        request.session["_pending_2fa"] = [1234, 1234, 1234]
        request.session["_next"] = "/acme/issues/"

        response = BaseView().handle_auth_required(request, organization_slug=".well-known")

        assert response.status_code == 302
        assert request.session["_pending_2fa"] == [1234, 1234, 1234]
        assert request.session["_next"] == "/acme/issues/"

    def test_without_pending_2fa_login_is_initiated(self) -> None:
        request = self._make_request("/acme/issues/")

        response = BaseView().handle_auth_required(request, organization_slug="acme")

        assert response.status_code == 302
        assert response["Location"] == reverse("sentry-auth-organization", args=["acme"])
        assert request.session["_next"] == "/acme/issues/"
