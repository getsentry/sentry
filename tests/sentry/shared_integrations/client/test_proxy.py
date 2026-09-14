import ipaddress
from unittest.mock import MagicMock, patch

import responses
from django.test import override_settings
from pytest import raises
from requests import PreparedRequest, Request, Response
from requests.adapters import HTTPAdapter
from requests.exceptions import ChunkedEncodingError

from sentry.constants import ObjectStatus
from sentry.net.http import Session
from sentry.shared_integrations.client.proxy import (
    IntegrationProxyClient,
    get_control_silo_ip_address,
    infer_org_integration,
)
from sentry.shared_integrations.exceptions import (
    ApiConnectionResetError,
    ApiError,
    ApiInvalidRequestError,
    ApiRestrictedIPError,
    IntegrationProxyInternalError,
)
from sentry.silo.base import SiloMode
from sentry.silo.util import (
    PROXY_INTERNAL_FAILURE_HEADER,
    PROXY_OI_HEADER,
    PROXY_PATH,
    PROXY_SIGNATURE_HEADER,
    PROXY_TIMEOUT_HEADER,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import assume_test_silo_mode

control_address = "http://controlserver"


class IntegrationProxyClientTest(TestCase):
    oi_id = 24
    base_url = "https://example.com"
    test_url = f"{base_url}/get?query=1&user=me"

    def setUp(self) -> None:
        class TestClient(IntegrationProxyClient):
            integration_type = "integration"
            integration_name = "test"
            base_url = self.base_url
            _use_proxy_url_for_tests = True

        self.client_cls = TestClient

    def test_infer_organization_is_active(self) -> None:
        integration = self.create_provider_integration(provider="slack", external_id="workspace:1")
        # Share the slack workspace across two organizations
        organization_invalid = self.create_organization()
        organization_valid = self.create_organization()
        # Create a valid one, and an invalid one
        org_integration_invalid = self.create_organization_integration(
            integration_id=integration.id,
            organization_id=organization_invalid.id,
            status=ObjectStatus.DISABLED,
        )
        org_integration_valid = self.create_organization_integration(
            integration_id=integration.id,
            organization_id=organization_valid.id,
            status=ObjectStatus.ACTIVE,
        )
        # Infer should always look for the first ACTIVE organization_integration
        assert infer_org_integration(integration_id=integration.id) == org_integration_valid.id
        with assume_test_silo_mode(SiloMode.CONTROL):
            org_integration_valid.delete()
        second_inference = infer_org_integration(integration_id=integration.id)
        assert second_inference is not org_integration_invalid.id
        assert second_inference is None

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    def test_authorize_request_noop(self) -> None:
        prepared_request = Request(method="GET", url=self.test_url).prepare()
        raw_headers = prepared_request.headers
        client = self.client_cls(org_integration_id=self.oi_id)
        client.authorize_request(prepared_request)
        assert prepared_request.headers == raw_headers

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    def test_authorize_request_basic(self) -> None:
        prepared_request = Request(method="POST", url=self.test_url).prepare()

        def authorize_request(prepared_request: PreparedRequest) -> PreparedRequest:
            prepared_request.headers["Authorization"] = "Bearer tkn"
            return prepared_request

        client = self.client_cls(org_integration_id=self.oi_id)

        with patch.object(client, "authorize_request", authorize_request):
            assert prepared_request.headers.get("Authorization") is None
            client.authorize_request(prepared_request)
            assert prepared_request.headers.get("Authorization") == "Bearer tkn"

    @patch.object(IntegrationProxyClient, "authorize_request")
    def test_finalize_request_noop(self, mock_authorize: MagicMock) -> None:
        """Only applies proxy details if the request originates from a region silo."""
        prepared_request = Request(method="PATCH", url=self.test_url).prepare()
        raw_url = prepared_request.url
        raw_headers = prepared_request.headers
        with override_settings(SILO_MODE=SiloMode.MONOLITH):
            client = self.client_cls(org_integration_id=self.oi_id)
            client.finalize_request(prepared_request)
            assert mock_authorize.called
            assert raw_url == prepared_request.url
            assert prepared_request.headers == raw_headers
        mock_authorize.reset_mock()
        with override_settings(SILO_MODE=SiloMode.CONTROL):
            client = self.client_cls(org_integration_id=self.oi_id)
            client.finalize_request(prepared_request)
            assert mock_authorize.called
            assert raw_url == prepared_request.url
            assert prepared_request.headers == raw_headers

    @patch.object(IntegrationProxyClient, "authorize_request")
    def test_finalize_request_region(self, mock_authorize: MagicMock) -> None:
        """In a region silo, should change the URL and headers"""
        prepared_request = Request(method="DELETE", url=self.test_url).prepare()
        raw_url = prepared_request.url
        raw_headers = prepared_request.headers
        for header in [PROXY_OI_HEADER, PROXY_SIGNATURE_HEADER, PROXY_PATH]:
            assert header not in raw_headers

        client = self.client_cls(org_integration_id=self.oi_id)
        client.finalize_request(prepared_request)
        assert not mock_authorize.called
        assert prepared_request.url != raw_url
        assert prepared_request.url == "http://controlserver/api/0/internal/integration-proxy/"
        for header in [PROXY_OI_HEADER, PROXY_SIGNATURE_HEADER, PROXY_PATH]:
            assert header in prepared_request.headers
        assert prepared_request.headers[PROXY_PATH] == "get?query=1&user=me"

    def test_set_proxy_request_options_forwards_timeout(self) -> None:
        """When proxying to control, the per-call timeout is forwarded as a header."""
        prepared_request = Request(method="GET", url=self.test_url).prepare()
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = True

        client.set_proxy_request_options(prepared_request, timeout=60.0)
        assert prepared_request.headers[PROXY_TIMEOUT_HEADER] == "60.0"

    def test_set_proxy_request_options_no_timeout(self) -> None:
        """A ``None`` timeout omits the header so control falls back to its default."""
        prepared_request = Request(method="GET", url=self.test_url).prepare()
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = True

        client.set_proxy_request_options(prepared_request, timeout=None)
        assert PROXY_TIMEOUT_HEADER not in prepared_request.headers

    def test_set_proxy_request_options_noop_without_proxy(self) -> None:
        """Outside the proxy-to-control path the header is never added."""
        prepared_request = Request(method="GET", url=self.test_url).prepare()
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = False

        client.set_proxy_request_options(prepared_request, timeout=60.0)
        assert PROXY_TIMEOUT_HEADER not in prepared_request.headers

    @patch.object(Session, "send", side_effect=ChunkedEncodingError("Connection broken"))
    def test_truncated_proxy_response_raises_connection_reset(
        self, mock_session_send: MagicMock
    ) -> None:
        """
        Control aborts a StreamingHttpResponse mid-body when the provider's stream breaks.
        The caller must see a connection failure rather than a raw requests exception it
        has no way to classify.
        """
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = True

        with raises(ApiConnectionResetError):
            client.get(f"{self.base_url}/some/endpoint")

    @patch.object(
        IntegrationProxyClient,
        "authorize_request",
        side_effect=lambda prepared_request: prepared_request,
    )
    @patch.object(Session, "send", side_effect=ChunkedEncodingError("Connection broken"))
    def test_truncated_response_propagates_unchanged_without_proxy(
        self, mock_session_send: MagicMock, mock_authorize: MagicMock
    ) -> None:
        """Outside the proxy-to-control path the exception is left exactly as-is."""
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = False

        with raises(ChunkedEncodingError):
            client.get(f"{self.base_url}/some/endpoint")

    @staticmethod
    def build_proxy_response(status_code: int, internal_failure: str | None = None) -> Response:
        """A response as the Control Silo proxy would return it."""
        response = Response()
        response.status_code = status_code
        response._content = b'{"detail": "nope"}'
        response.headers["Content-Type"] = "application/json"
        if internal_failure is not None:
            response.headers[PROXY_INTERNAL_FAILURE_HEADER] = internal_failure
        return response

    def test_internal_proxy_failure_is_distinguishable(self) -> None:
        """
        The proxy's own 400 must not reach the caller as a provider-shaped error. Without the
        header it would be indistinguishable from the third party answering 400.
        """
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = True

        with patch.object(
            Session, "send", return_value=self.build_proxy_response(400, internal_failure="true")
        ):
            with raises(IntegrationProxyInternalError) as exc_info:
                client.get(f"{self.base_url}/some/endpoint")

        # The status is preserved so callers reading `.code` keep working.
        assert exc_info.value.code == 400

    def test_upstream_failure_is_left_alone(self) -> None:
        """A failure the proxy attributes to the provider keeps its usual type."""
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = True

        with patch.object(
            Session, "send", return_value=self.build_proxy_response(503, internal_failure="false")
        ):
            with raises(ApiError) as exc_info:
                client.get(f"{self.base_url}/some/endpoint")

        assert not isinstance(exc_info.value, IntegrationProxyInternalError)
        assert exc_info.value.code == 503

    def test_response_without_header_is_unchanged(self) -> None:
        """
        A response predating the header, or from something other than the proxy, falls through
        to the existing status-based mapping rather than being assumed internal.
        """
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = True

        with patch.object(Session, "send", return_value=self.build_proxy_response(400)):
            with raises(ApiInvalidRequestError):
                client.get(f"{self.base_url}/some/endpoint")

    @patch.object(
        IntegrationProxyClient,
        "authorize_request",
        side_effect=lambda prepared_request: prepared_request,
    )
    def test_internal_failure_header_ignored_without_proxy(self, mock_authorize: MagicMock) -> None:
        """
        Outside the proxy-to-control path the header carries no authority — only the Control
        Silo sets it, and it is scrubbed from third-party responses.
        """
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = False

        with patch.object(
            Session, "send", return_value=self.build_proxy_response(400, internal_failure="true")
        ):
            with raises(ApiInvalidRequestError):
                client.get(f"{self.base_url}/some/endpoint")

    @patch("sentry.shared_integrations.client.proxy.get_control_silo_ip_address")
    @patch("socket.getaddrinfo")
    def test_invalid_control_silo_ip_address(
        self, mock_getaddrinfo: MagicMock, mock_get_control_silo_ip_address: MagicMock
    ) -> None:
        with (
            patch("sentry_sdk.capture_exception") as mock_capture_exception,
            raises(ApiRestrictedIPError),
        ):
            mock_get_control_silo_ip_address.return_value = ipaddress.ip_address("127.0.0.1")
            mock_getaddrinfo.return_value = [(2, 1, 6, "", ("172.31.255.255", 0))]
            client = self.client_cls(org_integration_id=self.oi_id)

            client.get(f"{self.base_url}/some/endpoint", params={"query": 1, "user": "me"})

        assert mock_capture_exception.call_count == 1
        err = mock_capture_exception.call_args.args[0]
        assert err.args == ("Disallowed Control Silo IP address: 172.31.255.255",)

    @patch("sentry.shared_integrations.client.proxy.is_control_silo_ip_address")
    @patch("sentry.shared_integrations.client.proxy.get_control_silo_ip_address")
    @patch("socket.getaddrinfo")
    def test_valid_control_silo_ip_address(
        self,
        mock_getaddrinfo: MagicMock,
        mock_get_control_silo_ip_address: MagicMock,
        mock_is_control_silo_ip_address: MagicMock,
    ) -> None:
        mock_get_control_silo_ip_address.return_value = ipaddress.ip_address("172.31.255.255")
        mock_getaddrinfo.return_value = [(2, 1, 6, "", ("172.31.255.255", 0))]
        client = self.client_cls(org_integration_id=self.oi_id)

        class BailOut(Exception):
            pass

        def test_is_control_silo_ip_address(ip: object) -> None:
            assert ip == "172.31.255.255"
            # We can't use responses library for this unit test as it hooks Session.send. So we assert that the
            # is_control_silo_ip_address function is properly called.
            raise BailOut()

        mock_is_control_silo_ip_address.side_effect = test_is_control_silo_ip_address

        with raises(BailOut):
            client.get(f"{self.base_url}/some/endpoint", params={"query": 1, "user": "me"})
        assert mock_is_control_silo_ip_address.call_count == 1

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @patch("sentry.net.socket.is_ipaddress_allowed")
    @patch("sentry.shared_integrations.client.proxy.is_control_silo_ip_address")
    @patch("sentry.shared_integrations.client.proxy.get_control_silo_ip_address")
    @patch("socket.getaddrinfo")
    def test_does_not_validate_control_silo_ip_address_in_control(
        self,
        mock_getaddrinfo: MagicMock,
        mock_get_control_silo_ip_address: MagicMock,
        mock_is_control_silo_ip_address: MagicMock,
        mock_is_ipaddress_allowed: MagicMock,
    ) -> None:
        mock_get_control_silo_ip_address.return_value = ipaddress.ip_address("172.31.255.255")
        mock_getaddrinfo.return_value = [(2, 1, 6, "", ("172.31.255.255", 0))]
        mock_is_ipaddress_allowed.return_value = True
        client = self.client_cls(org_integration_id=self.oi_id)

        class BailOut(Exception):
            pass

        def test_socket_connection(*args: object, **kwargs: object) -> None:
            # We can't use responses library for this unit test as it hooks Session.send. So we assert that the
            # socket connection is being opened.
            raise BailOut()

        with patch("socket.socket") as mock_socket, raises(BailOut):
            mock_socket.side_effect = test_socket_connection
            client.get(f"{self.base_url}/some/endpoint", params={"query": 1, "user": "me"})

        # Assert control silo ip address was not validated
        assert mock_get_control_silo_ip_address.call_count == 0
        assert mock_is_control_silo_ip_address.call_count == 0
        # But validation of is_ipaddress_allowed was used instead
        assert mock_is_ipaddress_allowed.call_count == 1

    @patch.object(Session, "send")
    def test_custom_timeout(self, mock_session_send: MagicMock) -> None:
        client = self.client_cls(org_integration_id=self.oi_id)
        response = MagicMock()
        response.status_code = 204
        mock_session_send.return_value = response

        client.get(f"{self.base_url}/some/endpoint", params={"query": 1, "user": "me"})
        assert mock_session_send.call_count == 1
        assert mock_session_send.mock_calls[0].kwargs["timeout"] == 10

    @responses.activate
    def test_retries_proxy_requests_by_default(self) -> None:
        proxy_url = "http://controlserver/api/0/internal/integration-proxy/"
        responses.add(responses.POST, proxy_url, status=503)
        responses.add(responses.POST, proxy_url, json={"ok": True})
        client = self.client_cls(org_integration_id=self.oi_id)

        with self.options({"hybridcloud.integrationproxy.retries": 1}):
            assert client.post("/some/endpoint").json == {"ok": True}

        assert len(responses.calls) == 2

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    def test_does_not_honor_retry_after_in_control(self) -> None:
        client = self.client_cls(org_integration_id=self.oi_id)
        adapter = client.build_session().get_adapter(self.base_url)
        assert isinstance(adapter, HTTPAdapter)
        retries = adapter.max_retries

        assert retries.total == 3
        assert retries.respect_retry_after_header is False
        assert retries.backoff_max == 60
        assert retries.retry_after_max == 60
        assert not retries.is_retry("GET", 429, has_retry_after=True)

    @override_settings(SILO_MODE=SiloMode.CELL)
    def test_does_not_honor_retry_after_in_cell(self) -> None:
        client = self.client_cls(org_integration_id=self.oi_id)
        adapter = client.build_session().get_adapter(self.base_url)
        assert isinstance(adapter, HTTPAdapter)
        retries = adapter.max_retries

        assert retries.respect_retry_after_header is False
        assert retries.backoff_max == 60
        assert retries.retry_after_max == 60
        assert retries.is_retry("POST", 503, has_retry_after=True)

    @override_settings(SILO_MODE=SiloMode.CELL)
    def test_retry_options_are_read_on_each_build_session(self) -> None:
        client = self.client_cls(org_integration_id=self.oi_id)

        with override_options(
            {
                "hybridcloud.integrationproxy.retry_max_sleep": 5,
                "hybridcloud.integrationproxy.respect_retry_after": True,
            }
        ):
            adapter = client.build_session().get_adapter(self.base_url)
            assert isinstance(adapter, HTTPAdapter)
            retries = adapter.max_retries
            assert retries.respect_retry_after_header is True
            assert retries.backoff_max == 5
            assert retries.retry_after_max == 5
            assert retries.is_retry("GET", 429, has_retry_after=True)

        adapter = client.build_session().get_adapter(self.base_url)
        assert isinstance(adapter, HTTPAdapter)
        retries = adapter.max_retries
        assert retries.respect_retry_after_header is False
        assert retries.backoff_max == 60
        assert retries.retry_after_max == 60


def test_get_control_silo_ip_address() -> None:
    with override_settings(SENTRY_CONTROL_ADDRESS=None):
        assert get_control_silo_ip_address() is None

    with override_settings(SENTRY_CONTROL_ADDRESS=control_address):
        get_control_silo_ip_address.cache_clear()
        with (
            patch("socket.gethostbyname") as mock_gethostbyname,
            patch("sentry_sdk.capture_exception") as mock_capture_exception,
        ):
            mock_gethostbyname.return_value = "172.31.255.255"
            assert get_control_silo_ip_address() == ipaddress.ip_address("172.31.255.255")
            assert mock_capture_exception.call_count == 0

        get_control_silo_ip_address.cache_clear()
        with (
            patch("socket.gethostbyname") as mock_gethostbyname,
            patch("urllib3.util.parse_url") as mock_parse_url,
            patch("sentry_sdk.capture_exception") as mock_capture_exception,
        ):
            mock_parse_url.return_value = MagicMock(host=None)
            assert get_control_silo_ip_address() is None
            assert mock_gethostbyname.call_count == 0
            assert mock_capture_exception.call_count == 1

            err = mock_capture_exception.call_args.args[0]
            assert err.args == (
                f"Unable to parse hostname of control silo address: {control_address}",
            )
