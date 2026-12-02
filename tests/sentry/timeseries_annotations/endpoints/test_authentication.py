from typing import cast

import pytest
from django.test import RequestFactory, override_settings
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from sentry.testutils.auth import generate_service_request_signature
from sentry.testutils.cases import TestCase
from sentry.testutils.requests import drf_request_from_request
from sentry.timeseries_annotations.endpoints.authentication import (
    FiretowerRpcPermission,
    FiretowerRpcSignatureAuthentication,
)

SECRET = ["firetower-test-secret"]


@override_settings(FIRETOWER_RPC_SHARED_SECRET=SECRET)
class FiretowerRpcSignatureAuthenticationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.auth = FiretowerRpcSignatureAuthentication()

    def _request(self, body: bytes = b'{"ok": true}') -> Request:
        return drf_request_from_request(
            RequestFactory().post("/test", data=body, content_type="application/json")
        )

    def test_valid_signature_authenticates(self) -> None:
        request = self._request()
        signature = generate_service_request_signature(
            request.path_info, request.body, SECRET, "Firetower"
        )
        request.META["HTTP_AUTHORIZATION"] = f"rpcsignature {signature}"

        result = self.auth.authenticate(request)
        assert result is not None
        user, token = result
        assert user.is_anonymous
        assert token == signature

    def test_invalid_signature_fails(self) -> None:
        request = self._request()
        request.META["HTTP_AUTHORIZATION"] = "rpcsignature rpc0:deadbeef"
        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)

    def test_no_signature_is_not_handled(self) -> None:
        # Without the rpcsignature header the authenticator declines, letting the next one run.
        assert self.auth.authenticate(self._request()) is None


class _FakeRequest:
    """Stand-in carrying only the two attributes the permission reads."""

    def __init__(self, auth: object, authenticator: object) -> None:
        self.auth = auth
        self.successful_authenticator = authenticator


class FiretowerRpcPermissionTest(TestCase):
    def test_grants_only_when_authenticated_by_firetower(self) -> None:
        permission = FiretowerRpcPermission()
        firetower = FiretowerRpcSignatureAuthentication()

        def check(auth: object, authenticator: object) -> bool:
            return permission.has_permission(
                cast(Request, _FakeRequest(auth, authenticator)), object()
            )

        assert check(None, firetower) is False
        assert check("token", firetower) is True
        assert check("token", object()) is False
