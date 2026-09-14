from __future__ import annotations

import ipaddress
import logging
import socket
from collections.abc import Mapping
from functools import lru_cache
from typing import Any
from urllib.parse import ParseResult, urljoin, urlparse

import sentry_sdk
import urllib3
from django.conf import settings
from django.utils.encoding import force_str
from requests import PreparedRequest, Response
from requests.adapters import Retry
from requests.exceptions import ChunkedEncodingError

from sentry import options
from sentry.constants import ObjectStatus
from sentry.db.postgres.transactions import in_test_hide_transaction_boundary
from sentry.http import build_session
from sentry.integrations.client import ApiClient
from sentry.integrations.services.integration.service import integration_service
from sentry.net.http import SafeSession
from sentry.shared_integrations.client.base import SessionSettings
from sentry.shared_integrations.exceptions import (
    ApiConnectionResetError,
    IntegrationProxyInternalError,
)
from sentry.silo.base import SiloMode, control_silo_function
from sentry.silo.util import (
    DEFAULT_REQUEST_BODY,
    PROXY_BASE_PATH,
    PROXY_BASE_URL_HEADER,
    PROXY_INTERNAL_FAILURE_HEADER,
    PROXY_KEYID_HEADER,
    PROXY_OI_HEADER,
    PROXY_PATH,
    PROXY_SIGNATURE_HEADER,
    PROXY_TIMEOUT_HEADER,
    encode_proxy_timeout,
    encode_subnet_signature,
    trim_leading_slashes,
)
from sentry.utils.env import in_test_environment

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_control_silo_ip_address() -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    address: str | None = settings.SENTRY_CONTROL_ADDRESS
    if address is None:
        return None

    url = urllib3.util.parse_url(address)
    if url.host:
        # This is an IPv4 address.
        # In the future we can consider adding IPv4/v6 dual stack support if and when we start using IPv6 addresses.
        ip = socket.gethostbyname(url.host)
        return ipaddress.ip_address(force_str(ip, strings_only=True))
    else:
        sentry_sdk.capture_exception(
            Exception(f"Unable to parse hostname of control silo address: {address}")
        )
    return None


def is_control_silo_ip_address(ip: str) -> bool:
    ip_address = ipaddress.ip_address(force_str(ip, strings_only=True))

    expected_address = get_control_silo_ip_address()
    result = ip_address == expected_address

    if not result:
        sentry_sdk.capture_exception(Exception(f"Disallowed Control Silo IP address: {ip}"))
    return result


def infer_org_integration(
    integration_id: int, ctx_logger: logging.Logger | None = None
) -> int | None:
    """
    Given an integration_id, return the first associated org_integration_id.
    The IntegrationProxyClient requires org_integration context to proxy requests properly
    but sometimes clients don't have context on the specific organization issuing a request.
    In those situations, we just grab the first organization and log this assumption.
    """
    org_integration_id = None
    with in_test_hide_transaction_boundary():
        org_integrations = integration_service.get_organization_integrations(
            integration_id=integration_id,
            # NOTE: This is to resolve #inc-649, but will allow organizations with disabled slack
            # integrations to use the existing credentials if another organization has it
            # enabled. A true fix would be to remove usage of infer_org_integration, and ensure
            # all callers pass in an organization_id/organization_integration_id.
            status=ObjectStatus.ACTIVE,
        )
    if len(org_integrations) > 0:
        org_integration_id = org_integrations[0].id
        if ctx_logger:
            ctx_logger.info(
                "infer_organization_from_integration",
                extra={
                    "integration_id": integration_id,
                    "org_integration_id": org_integration_id,
                },
            )
    return org_integration_id


def get_proxy_url() -> str:
    assert settings.SENTRY_CONTROL_ADDRESS is not None
    return urljoin(settings.SENTRY_CONTROL_ADDRESS, PROXY_BASE_PATH)


class IntegrationProxyClient(ApiClient):
    """
    Universal Client to access third-party resources safely in Hybrid Cloud.
    Requests to third parties must always exit the Sentry subnet via the Control Silo, and only
    add sensitive credentials at that stage.

    When testing, client requests will always go to the base_url unless `self._use_proxy_url_for_tests`
    is set to True. Enable to test proxying locally.
    """

    _should_proxy_to_control = False
    _use_proxy_url_for_tests = False
    disable_proxy_retries = False

    def __init__(
        self,
        integration_id: int | None = None,
        org_integration_id: int | None = None,
        keyid: str | None = None,
        verify_ssl: bool = True,
        logging_context: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(
            verify_ssl=verify_ssl, logging_context=logging_context, integration_id=integration_id
        )
        self.org_integration_id = org_integration_id
        self.keyid = keyid

        # The default timeout value for the APIClient and the CellSiloClient is 30 seconds.
        # If the request flow for processing a Webhook outbox message is between the CellSiloClient and the
        # IntegrationProxyClient, then the IntegrationProxyClient will need to have a smaller timeout value.
        # Otherwise, the CellSiloClient will timeout before it can receive a response from the IntegrationProxyClient.
        self.timeout = 10

        if self.determine_whether_should_proxy_to_control():
            self._should_proxy_to_control = True
            self.proxy_url = get_proxy_url()

        if in_test_environment() and not self._use_proxy_url_for_tests:
            logger.info("proxy_disabled_in_test_env")
            self.proxy_url = self.base_url

    def build_session(self) -> SafeSession:
        """
        Generates a safe Requests session for the API client to use.
        This injects a custom is_ipaddress_permitted function to allow only connections to the IP address of the Control Silo.

        We only validate the IP address from within the Region Silo.
        For all other silo modes, we use the default is_ipaddress_permitted function, which tests against SENTRY_DISALLOWED_IPS.
        """
        # Default settings for these in urllib3 are way too high, so make
        # them option configurable for us to tune them.
        max_retry_sleep = options.get("hybridcloud.integrationproxy.retry_max_sleep")
        respect_retry_after = options.get("hybridcloud.integrationproxy.respect_retry_after")
        if SiloMode.get_current_mode() == SiloMode.CELL:
            return build_session(
                is_ipaddress_permitted=is_control_silo_ip_address,
                max_retries=0
                if self.disable_proxy_retries
                else Retry(
                    total=options.get("hybridcloud.integrationproxy.retries"),
                    backoff_factor=0.1,
                    status_forcelist=[503],
                    allowed_methods=["PATCH", "HEAD", "PUT", "GET", "DELETE", "POST"],
                    respect_retry_after_header=respect_retry_after,
                    backoff_max=max_retry_sleep,
                    retry_after_max=max_retry_sleep,
                ),
            )
        return build_session(
            max_retries=Retry(
                total=3,
                respect_retry_after_header=respect_retry_after,
                backoff_max=max_retry_sleep,
                retry_after_max=max_retry_sleep,
            )
        )

    def _do_send(
        self, session: SafeSession, request: PreparedRequest, session_settings: SessionSettings
    ) -> Response:
        try:
            response = super()._do_send(session, request, session_settings)
        except ChunkedEncodingError as e:
            if not self._should_proxy_to_control:
                raise
            # The Control Silo aborted its StreamingHttpResponse partway through the body
            # (see integration_proxy.iter_response), so what we have is truncated. Surface
            # that as a connection failure rather than letting a raw requests exception
            # escape, which callers have no way to classify.
            self.track_response_data("chunked_encoding_error", e)
            raise ApiConnectionResetError("Proxied response truncated", url=request.url) from e

        if (
            self._should_proxy_to_control
            and response.headers.get(PROXY_INTERNAL_FAILURE_HEADER) == "true"
        ):
            # The proxy failed before or instead of reaching the third party, so this status
            # is ours. Raise here, before _request can map it to a provider-shaped error that
            # the caller would blame the integration for. Reading the body is safe: region
            # callers never stream, so nothing is consumed out from under them.
            error = IntegrationProxyInternalError(
                response.text, response.status_code, url=request.url
            )
            # Raising from _do_send skips both of _request's track_response_data calls, so
            # emit it here or these requests vanish from the http_response metric.
            self.track_response_data(response.status_code, error, resp=response)
            raise error

        return response

    @staticmethod
    def determine_whether_should_proxy_to_control() -> bool:
        return (
            SiloMode.get_current_mode() == SiloMode.CELL
            and getattr(settings, "SENTRY_SUBNET_SECRET", None) is not None
            and getattr(settings, "SENTRY_CONTROL_ADDRESS", None) is not None
        )

    @control_silo_function
    def authorize_request(self, prepared_request: PreparedRequest) -> PreparedRequest:
        """
        Used in the Control Silo to authorize all outgoing requests to the service provider.
        """
        return prepared_request

    def finalize_request(self, prepared_request: PreparedRequest) -> PreparedRequest:
        """
        Every request through these subclassed clients run this method.
        If running as a monolith/control, we must authorize each request before sending.
        If running as a region, we don't authorize and instead, send it to our proxy endpoint,
        where tokens are added in by Control Silo. We do this to avoid race conditions around
        stale tokens and centralize token refresh flows.
        """
        if not self._should_proxy_to_control or not prepared_request.url:
            prepared_request = self.authorize_request(prepared_request=prepared_request)
            return prepared_request

        assert self.base_url and self.proxy_url

        base_url = self.base_url.rstrip("/")
        if not prepared_request.url.startswith(base_url):
            parsed = urlparse(prepared_request.url)
            proxy_path = parsed.path
            base_url = ParseResult(
                scheme=parsed.scheme,
                netloc=parsed.netloc,
                path="",
                params="",
                query="",
                fragment="",
            ).geturl()
            base_url = base_url.rstrip("/")

        # E.g. client.get("/chat.postMessage") -> proxy_path = 'chat.postMessage'
        proxy_path = trim_leading_slashes(prepared_request.url[len(base_url) :])
        proxy_url = self.proxy_url.rstrip("/")

        url = f"{proxy_url}/"

        if (
            not self._should_proxy_to_control
            or (in_test_environment() and not self._use_proxy_url_for_tests)
            and proxy_path
        ):
            # When proxying to control is disabled, or in the default test environment
            # This proxy acts as a passthrough, so we need to append the path directly
            url = f"{url}{proxy_path}".rstrip("/")

        request_body = prepared_request.body
        if not isinstance(request_body, bytes):
            request_body = request_body.encode("utf-8") if request_body else DEFAULT_REQUEST_BODY
        prepared_request.headers[PROXY_OI_HEADER] = str(self.org_integration_id)
        prepared_request.headers[PROXY_PATH] = proxy_path
        if self.keyid:
            prepared_request.headers[PROXY_KEYID_HEADER] = str(self.keyid)
        prepared_request.headers[PROXY_BASE_URL_HEADER] = base_url
        assert settings.SENTRY_SUBNET_SECRET is not None
        prepared_request.headers[PROXY_SIGNATURE_HEADER] = encode_subnet_signature(
            secret=settings.SENTRY_SUBNET_SECRET,
            base_url=base_url,
            path=proxy_path,
            identifier=str(self.org_integration_id),
            request_body=request_body,
        )
        prepared_request.url = url
        return prepared_request

    def set_proxy_request_options(
        self,
        prepared_request: PreparedRequest,
        timeout: int | float | tuple[float, float] | None,
    ) -> None:
        """
        Forward the resolved per-call timeout to the Control Silo proxy so the
        downstream request to the service provider stays open as long as the
        caller intended, instead of falling back to the Control Silo client's
        default timeout.
        """
        if not self._should_proxy_to_control:
            return

        encoded = encode_proxy_timeout(timeout)
        if encoded is not None:
            prepared_request.headers[PROXY_TIMEOUT_HEADER] = encoded
