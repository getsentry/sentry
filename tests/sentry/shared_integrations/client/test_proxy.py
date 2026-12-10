import ipaddress
from unittest.mock import MagicMock, patch

import responses
from django.test import override_settings
from pytest import raises
from requests import PreparedRequest, Request
from requests.adapters import HTTPAdapter

from sentry.constants import ObjectStatus
from sentry.net.http import Session
from sentry.shared_integrations.client.proxy import (
    IntegrationProxyClient,
    get_control_silo_ip_address,
    infer_org_integration,
)
from sentry.shared_integrations.exceptions import (
    ApiError,
    ApiHostError,
    ApiTimeoutError,
    ProxiedApiAuthorizationError,
    ProxiedApiHostError,
)
from sentry.silo.base import SiloMode
from sentry.silo.util import (
    PROXY_ERROR_HEADER,
    PROXY_OI_HEADER,
    PROXY_PATH,
    PROXY_PROVIDER_STATUS_HEADER,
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

    @patch("sentry.shared_integrations.client.proxy.get_control_silo_ip_address")
    @patch("socket.getaddrinfo")
    def test_invalid_control_silo_ip_address(
        self, mock_getaddrinfo: MagicMock, mock_get_control_silo_ip_address: MagicMock
    ) -> None:
        with patch("sentry_sdk.capture_exception") as mock_capture_exception, raises(ApiHostError):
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
        send_call = mock_session_send.mock_calls[0]
        # Control gets the caller's timeout; the cell waits for control a little longer.
        assert send_call.args[0].headers[PROXY_TIMEOUT_HEADER] == "10"
        assert send_call.kwargs["timeout"] == (10, 12.0)

    def test_session_timeout_adds_margin_to_read_timeout(self) -> None:
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = True

        assert client._build_session_settings(10, False)["timeout"] == (10, 12.0)
        assert client._build_session_settings((3.0, 10.0), False)["timeout"] == (3.0, 12.0)

    def test_session_timeout_margin_is_configurable(self) -> None:
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = True

        with self.options({"hybridcloud.integrationproxy.cell_timeout_margin": 5.0}):
            assert client._build_session_settings(10, False)["timeout"] == (10, 15.0)

    def test_session_timeout_unchanged_without_proxy(self) -> None:
        client = self.client_cls(org_integration_id=self.oi_id)
        client._should_proxy_to_control = False

        assert client._build_session_settings(10, False)["timeout"] == 10
        assert client._build_session_settings((3.0, 10.0), False)["timeout"] == (3.0, 10.0)

    @responses.activate
    def test_retries_proxy_requests_by_default(self) -> None:
        proxy_url = "http://controlserver/api/0/internal/integration-proxy/"
        responses.add(responses.POST, proxy_url, status=503)
        responses.add(responses.POST, proxy_url, json={"ok": True})
        client = self.client_cls(org_integration_id=self.oi_id)

        with self.options({"hybridcloud.integrationproxy.retries": 1}):
            assert client.post("/some/endpoint").json == {"ok": True}

        assert len(responses.calls) == 2

    @responses.activate
    def test_unreachable_provider_is_not_retried(self) -> None:
        proxy_url = "http://controlserver/api/0/internal/integration-proxy/"
        responses.add(
            responses.POST, proxy_url, status=502, headers={PROXY_ERROR_HEADER: "host_unreachable"}
        )
        client = self.client_cls(org_integration_id=self.oi_id)

        with raises(
            ProxiedApiHostError,
            match=r"^Unable to reach host: example.com \(via integration proxy\)$",
        ):
            client.post("/some/endpoint")

        assert len(responses.calls) == 1

    @responses.activate
    def test_failed_authorization_is_not_retried(self) -> None:
        proxy_url = "http://controlserver/api/0/internal/integration-proxy/"
        responses.add(
            responses.GET,
            proxy_url,
            status=502,
            headers={
                PROXY_ERROR_HEADER: "authorization_failed",
                PROXY_PROVIDER_STATUS_HEADER: "404",
            },
        )
        client = self.client_cls(org_integration_id=self.oi_id)

        with raises(
            ProxiedApiAuthorizationError,
            match=r"^Unable to authorize the request to host: example.com \(via integration proxy\)$",
        ) as excinfo:
            client.get("/some/endpoint")

        assert excinfo.value.provider_status == 404
        assert len(responses.calls) == 1

    @responses.activate
    def test_provider_timeout_is_not_retried_for_writes(self) -> None:
        proxy_url = "http://controlserver/api/0/internal/integration-proxy/"
        responses.add(
            responses.POST, proxy_url, status=504, headers={PROXY_ERROR_HEADER: "host_timeout"}
        )
        client = self.client_cls(org_integration_id=self.oi_id)

        with raises(
            ApiTimeoutError,
            match=r"^Timed out attempting to reach host: example.com \(via integration proxy\)$",
        ):
            client.post("/some/endpoint")

        assert len(responses.calls) == 1

    @responses.activate
    def test_provider_timeout_is_retried_once(self) -> None:
        proxy_url = "http://controlserver/api/0/internal/integration-proxy/"
        responses.add(
            responses.GET, proxy_url, status=504, headers={PROXY_ERROR_HEADER: "host_timeout"}
        )
        responses.add(responses.GET, proxy_url, json={"ok": True})
        client = self.client_cls(org_integration_id=self.oi_id)

        assert client.get("/some/endpoint").json == {"ok": True}
        assert len(responses.calls) == 2

    @responses.activate
    def test_provider_timeout_gives_up_after_one_retry(self) -> None:
        proxy_url = "http://controlserver/api/0/internal/integration-proxy/"
        for _ in range(3):
            responses.add(
                responses.GET, proxy_url, status=504, headers={PROXY_ERROR_HEADER: "host_timeout"}
            )
        client = self.client_cls(org_integration_id=self.oi_id)

        with raises(ApiTimeoutError):
            client.get("/some/endpoint")

        assert len(responses.calls) == 2

    @responses.activate
    def test_provider_timeout_is_not_retried_for_put(self) -> None:
        proxy_url = "http://controlserver/api/0/internal/integration-proxy/"
        responses.add(
            responses.PUT, proxy_url, status=504, headers={PROXY_ERROR_HEADER: "host_timeout"}
        )
        client = self.client_cls(org_integration_id=self.oi_id)

        with raises(ApiTimeoutError):
            client.put("/some/endpoint")

        assert len(responses.calls) == 1

    @responses.activate
    def test_provider_timeout_is_not_retried_when_retries_are_disabled(self) -> None:
        proxy_url = "http://controlserver/api/0/internal/integration-proxy/"
        responses.add(
            responses.GET, proxy_url, status=504, headers={PROXY_ERROR_HEADER: "host_timeout"}
        )
        client = self.client_cls(org_integration_id=self.oi_id)
        client.disable_proxy_retries = True

        with raises(ApiTimeoutError):
            client.get("/some/endpoint")

        assert len(responses.calls) == 1

    @responses.activate
    def test_provider_gateway_timeout_is_not_retried(self) -> None:
        proxy_url = "http://controlserver/api/0/internal/integration-proxy/"
        responses.add(responses.GET, proxy_url, status=504, body="Gateway Timeout")
        client = self.client_cls(org_integration_id=self.oi_id)

        with raises(ApiError):
            client.get("/some/endpoint")

        assert len(responses.calls) == 1

    @responses.activate
    def test_provider_server_error_is_not_retried(self) -> None:
        proxy_url = "http://controlserver/api/0/internal/integration-proxy/"
        responses.add(responses.POST, proxy_url, status=502, body="Bad Gateway")
        client = self.client_cls(org_integration_id=self.oi_id)

        with raises(ApiError) as exc_info:
            client.post("/some/endpoint")

        assert type(exc_info.value) is ApiError
        assert exc_info.value.code == 502
        assert len(responses.calls) == 1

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

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    def test_no_retries_in_control_when_disabled(self) -> None:
        client = self.client_cls(org_integration_id=self.oi_id)
        client.disable_proxy_retries = True
        adapter = client.build_session().get_adapter(self.base_url)
        assert isinstance(adapter, HTTPAdapter)

        assert adapter.max_retries.total == 0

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
