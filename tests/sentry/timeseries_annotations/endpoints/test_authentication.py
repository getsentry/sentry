import pytest
from django.test import RequestFactory, override_settings
from rest_framework.exceptions import AuthenticationFailed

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

    def _request(self, body: bytes = b'{"ok": true}'):
        return drf_request_from_request(
            RequestFactory().post("/test", data=body, content_type="application/json")
        )

    def test_valid_signature_authenticates(self) -> None:
        request = self._request()
        signature = generate_service_request_signature(
            request.path_info, request.body, SECRET, "Firetower"
        )
        request.META["HTTP_AUTHORIZATION"] = f"rpcsignature {signature}"

        user, token = self.auth.authenticate(request)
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
    def __init__(self, auth: object, authenticator: object) -> None:
        self.auth = auth
        self.successful_authenticator = authenticator


class FiretowerRpcPermissionTest(TestCase):
    def test_grants_only_when_authenticated_by_firetower(self) -> None:
        permission = FiretowerRpcPermission()
        firetower = FiretowerRpcSignatureAuthentication()

        assert permission.has_permission(_FakeRequest(None, firetower), object()) is False
        assert permission.has_permission(_FakeRequest("token", firetower), object()) is True
        assert permission.has_permission(_FakeRequest("token", object()), object()) is False
