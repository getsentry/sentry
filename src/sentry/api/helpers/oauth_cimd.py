"""Validation and retrieval of OAuth Client ID Metadata Documents."""

import re
import socket
from contextlib import suppress
from dataclasses import dataclass
from ipaddress import ip_address
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Any
from urllib.parse import SplitResult, unquote, urlsplit

import sentry_sdk
from requests import Request, Response
from requests.exceptions import RequestException, Timeout
from urllib3.exceptions import ReadTimeoutError

from sentry.exceptions import RestrictedIPAddress
from sentry.net.http import SafeSession, observe_safe_connections
from sentry.utils import json
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor

MAX_CLIENT_ID_LENGTH = 2048
MAX_CLIENT_NAME_LENGTH = 64
# Match the storage limit for ApiGrant.redirect_uri.
MAX_REDIRECT_URI_LENGTH = 255
MAX_DOCUMENT_SIZE = 64 * 1024
FETCH_TIMEOUT = 5
MAX_CONCURRENT_FETCHES = 8
_fetch_slots = BoundedSemaphore(MAX_CONCURRENT_FETCHES)
_fetch_executor = ContextPropagatingThreadPoolExecutor(
    max_workers=MAX_CONCURRENT_FETCHES, thread_name_prefix="oauth-cimd"
)
SHARED_SECRET_AUTH_METHODS = ("client_secret_basic", "client_secret_post", "client_secret_jwt")
PRIVATE_JWK_MEMBERS = {"d", "p", "q", "dp", "dq", "qi", "oth", "k"}
UNSAFE_REDIRECT_SCHEMES = {"javascript", "data", "vbscript", "file", "mailto", "blob"}

ERR_INVALID_CLIENT_ID_URL = "Invalid client ID URL"
ERR_INVALID_REDIRECT_URIS = "Invalid redirect URIs"
ERR_INVALID_FIELD = "Invalid {field}"
ERR_UNSUPPORTED_CLIENT_AUTHENTICATION = "Unsupported client authentication"
ERR_INCONSISTENT_SIGNING_ALGORITHMS = "Inconsistent client authentication signing algorithms"
ERR_UNSUPPORTED_CLIENT_CREDENTIALS = "Unsupported client credentials"
ERR_INVALID_JWKS_URI = "Invalid jwks_uri"
ERR_INVALID_PUBLIC_JWKS = "Invalid public JWKS"
ERR_UNSUPPORTED_GRANT_TYPES = "Unsupported grant types"
ERR_UNSUPPORTED_RESPONSE_TYPES = "Unsupported response types"
ERR_INVALID_CLIENT_NAME = "Invalid client name"
ERR_CLIENT_ID_MISMATCH = "Client ID mismatch"

ERR_DOCUMENT_UNAVAILABLE = "Client document temporarily unavailable"
ERR_HTTP_STATUS = "Client document returned an error"
ERR_FETCH_TIMEOUT = "Client document fetch timed out"
ERR_INVALID_CONTENT_LENGTH = "Invalid Content-Length"
ERR_DOCUMENT_TOO_LARGE = "Client document is too large"
ERR_INVALID_DOCUMENT = "Invalid client document"
ERR_FETCH_FAILED = "Client document fetch failed"
ERR_RESTRICTED_ADDRESS = "Client document points to a restricted address"


class CIMDError(Exception):
    """A client document cannot be used for an authorization request."""


class CIMDTransientError(CIMDError):
    """The document could not be retrieved right now."""


@dataclass(frozen=True)
class CIMDMetadata:
    client_id: str
    client_name: str
    redirect_uris: tuple[str, ...]
    cache_control: str | None


def _is_control_character(character: str) -> bool:
    return ord(character) < 0x20 or 0x7F <= ord(character) <= 0x9F


def _has_invalid_url_characters(url: str) -> bool:
    return any(c.isspace() or _is_control_character(c) or c == "\\" for c in url)


def validate_client_id_url(client_id: str) -> None:
    """Validate a Client Identifier URL against CIMD draft-03 §3.

    https://datatracker.ietf.org/doc/html/draft-ietf-oauth-client-id-metadata-document-03#section-3

    Sentry caps client IDs at 2,048 characters to allow long URLs while bounding
    storage requirements. Sentry also rejects port 0 because Requests silently
    drops it and fetches the document on the default HTTPS port instead.
    """
    # Check the raw ID first. urlsplit strips some whitespace and browsers can
    # interpret backslashes as path separators in HTTPS URLs.
    if (
        not client_id
        or len(client_id) > MAX_CLIENT_ID_LENGTH
        or not client_id.isascii()
        or _has_invalid_url_characters(client_id)
    ):
        raise CIMDError(ERR_INVALID_CLIENT_ID_URL)
    try:
        url = urlsplit(client_id)
        # Accessing .port triggers urlsplit's port validation.
        port = url.port
        # Decode only for the dot-segment check. unquote leaves malformed
        # percent escapes intact, so we check those separately below.
        decoded_path = unquote(url.path, errors="strict")
    except ValueError as exc:
        raise CIMDError(ERR_INVALID_CLIENT_ID_URL) from exc
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or "#" in client_id  # url.fragment misses a trailing empty fragment.
        or not url.path.startswith("/")
        or url.path == "/"
        # Requests silently drops port 0, violating CIMD's requirement that
        # the fetched URL exactly match the client ID.
        or port == 0
        or re.search(r"%(?![0-9a-fA-F]{2})", url.path)
        or any(segment in (".", "..") for segment in decoded_path.split("/"))
    ):
        raise CIMDError(ERR_INVALID_CLIENT_ID_URL)


def _parse_supported_redirect_uri(uri: str) -> SplitResult | None:
    """Reject invalid callbacks and skip valid ones Sentry cannot use."""
    # ApiApplication stores one callback per line. Reject embedded separators
    # before parsing can strip them or storage can turn one URI into several.
    if _has_invalid_url_characters(uri):
        raise CIMDError(ERR_INVALID_REDIRECT_URIS)
    try:
        target = urlsplit(uri)
        port = target.port
    except ValueError as exc:
        raise CIMDError(ERR_INVALID_REDIRECT_URIS) from exc
    if (
        not target.scheme
        or target.scheme in UNSAFE_REDIRECT_SCHEMES
        or (target.scheme == "https" and not target.hostname)
        or target.username is not None
        or target.password is not None
        or "#" in uri
        or port == 0
        # Native clients can receive the code on a local HTTP listener (RFC 8252 §7.3).
        or (target.scheme == "http" and not is_http_loopback(target))
    ):
        raise CIMDError(ERR_INVALID_REDIRECT_URIS)
    if target.scheme not in ("http", "https") or len(uri) > MAX_REDIRECT_URI_LENGTH:
        return None
    return target


def parse_cimd_redirect_uri(uri: object) -> SplitResult:
    # A document can list alternatives, but the callback selected for an
    # authorization request must itself be usable.
    if not isinstance(uri, str):
        raise CIMDError(ERR_INVALID_REDIRECT_URIS)
    target = _parse_supported_redirect_uri(uri)
    if target is None:
        raise CIMDError(ERR_INVALID_REDIRECT_URIS)
    return target


def is_http_loopback(uri: SplitResult) -> bool:
    if uri.scheme != "http" or uri.hostname is None:
        return False
    if uri.hostname == "localhost":
        return True
    try:
        return ip_address(uri.hostname).is_loopback
    except ValueError:
        return False


def _optional_string(document: dict[str, object], field: str) -> str | None:
    if field not in document:
        return None
    value = document[field]
    if not isinstance(value, str):
        raise CIMDError(ERR_INVALID_FIELD.format(field=field))
    return value


def _optional_string_list(document: dict[str, object], field: str) -> list[str] | None:
    if field not in document:
        return None
    values = document[field]
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise CIMDError(ERR_INVALID_FIELD.format(field=field))
    return values


def _validate_client_authentication(document: dict[str, object]) -> None:
    methods = _optional_string_list(document, "token_endpoint_auth_methods_supported")
    method = _optional_string(document, "token_endpoint_auth_method")
    # CIMD documents are public. Shared-secret methods are forbidden even
    # when the client also advertises a method we support.
    if method in SHARED_SECRET_AUTH_METHODS or (
        methods is not None and any(value in SHARED_SECRET_AUTH_METHODS for value in methods)
    ):
        raise CIMDError(ERR_UNSUPPORTED_CLIENT_AUTHENTICATION)
    # CIMD defaults to "none" when both fields are absent. Sentry requires
    # "none" for public clients but allows additional methods for other servers.
    if methods is None:
        methods = ["none" if method is None else method]
    if "none" not in methods or (method is not None and method not in methods):
        raise CIMDError(ERR_UNSUPPORTED_CLIENT_AUTHENTICATION)

    # As with the auth method, the singular algorithm must appear in the
    # advertised list when clients publish both forms.
    algorithm = _optional_string(document, "token_endpoint_auth_signing_alg")
    algorithms = _optional_string_list(document, "token_endpoint_auth_signing_alg_values_supported")
    if algorithm is not None and algorithms is not None and algorithm not in algorithms:
        raise CIMDError(ERR_INCONSISTENT_SIGNING_ALGORITHMS)


def _validate_client_credentials(document: dict[str, object]) -> None:
    if any(key in document for key in ("client_secret", "client_secret_expires_at")):
        raise CIMDError(ERR_UNSUPPORTED_CLIENT_CREDENTIALS)
    # Clients can publish public keys inline or by reference, never both.
    # Check inline keys for private material without fetching remote keys.
    jwks_uri = _optional_string(document, "jwks_uri")
    if jwks_uri is not None:
        try:
            uri = urlsplit(jwks_uri)
        except ValueError as exc:
            raise CIMDError(ERR_INVALID_JWKS_URI) from exc
        if uri.scheme not in ("http", "https") or not uri.hostname:
            raise CIMDError(ERR_INVALID_JWKS_URI)
    if "jwks" in document:
        jwks = document["jwks"]
        if jwks_uri is not None or not isinstance(jwks, dict):
            raise CIMDError(ERR_UNSUPPORTED_CLIENT_CREDENTIALS)
        keys = jwks.get("keys")
        if not isinstance(keys, list) or any(
            not isinstance(key, dict) or PRIVATE_JWK_MEMBERS.intersection(key) for key in keys
        ):
            raise CIMDError(ERR_INVALID_PUBLIC_JWKS)


def _validate_grant_and_response_types(document: dict[str, object]) -> None:
    # Omitted fields default to the authorization code flow. Explicit lists
    # must include that flow but can also advertise others.
    grant_types = _optional_string_list(document, "grant_types")
    if grant_types is not None and "authorization_code" not in grant_types:
        raise CIMDError(ERR_UNSUPPORTED_GRANT_TYPES)
    response_types = _optional_string_list(document, "response_types")
    if response_types is not None and "code" not in response_types:
        raise CIMDError(ERR_UNSUPPORTED_RESPONSE_TYPES)


def _validate_redirect_uris(document: dict[str, object]) -> tuple[str, ...]:
    # Native clients may advertise additional callbacks that Sentry cannot use.
    redirects = tuple(
        uri
        for uri in _optional_string_list(document, "redirect_uris") or ()
        if _parse_supported_redirect_uri(uri) is not None
    )
    if not redirects:
        raise CIMDError(ERR_INVALID_REDIRECT_URIS)
    return redirects


def _validate_client_name(document: dict[str, object]) -> str:
    name = document.get("client_name")
    # MCP requires a display name. Exclude control characters from consent
    # text and respect the storage limit for ApiApplication.name.
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name) > MAX_CLIENT_NAME_LENGTH
        or any(_is_control_character(c) for c in name)
    ):
        raise CIMDError(ERR_INVALID_CLIENT_NAME)
    return name


def validate_metadata(
    client_id: str, document: object, cache_control: str | None = None
) -> CIMDMetadata:
    validate_client_id_url(client_id)
    return _validate_metadata(client_id, document, cache_control)


def _validate_metadata(client_id: str, document: object, cache_control: str | None) -> CIMDMetadata:
    """Validate the document after the caller has checked the client ID URL."""
    # CIMD requires exact string equality. Normalizing the URL could merge
    # distinct client IDs, such as URLs with and without an explicit :443.
    if not isinstance(document, dict) or document.get("client_id") != client_id:
        raise CIMDError(ERR_CLIENT_ID_MISMATCH)
    _validate_client_authentication(document)
    _validate_client_credentials(document)
    _validate_grant_and_response_types(document)
    redirects = _validate_redirect_uris(document)
    return CIMDMetadata(
        client_id=client_id,
        client_name=_validate_client_name(document),
        redirect_uris=redirects,
        cache_control=cache_control,
    )


def _validate_response_status(status_code: int) -> None:
    # A temporary outage or rate limit doesn't invalidate the client's metadata.
    if status_code in (408, 429) or 500 <= status_code < 600:
        raise CIMDTransientError(ERR_DOCUMENT_UNAVAILABLE)
    if status_code != 200:
        raise CIMDError(ERR_HTTP_STATUS)


class _FetchConnection:
    def __init__(self) -> None:
        self._lock = Lock()
        self._socket: socket.socket | None = None
        self._cancelled = False

    def track(self, connection: socket.socket) -> None:
        with self._lock:
            if self._cancelled:
                raise TimeoutError
            # TLS takes ownership of the original descriptor. Keep a duplicate
            # so shutdown can interrupt TLS and buffered HTTP reads alike.
            self._socket = connection.dup()

    def close(self, *, cancel: bool = False) -> None:
        with self._lock:
            self._cancelled |= cancel
            if self._socket is not None:
                if cancel:
                    with suppress(OSError):
                        self._socket.shutdown(socket.SHUT_RDWR)
                self._socket.close()
                self._socket = None


def _check_response_status(response: Response, **kwargs: Any) -> None:
    # Requests prepares Response.next even with allow_redirects=False, and
    # consumes redirect bodies in the process. Reject before it gets that far.
    if response.status_code != 200:
        response.close()
        _validate_response_status(response.status_code)


def _read_metadata_document(response: Response) -> object:
    content_length = response.headers.get("Content-Length")
    if content_length is not None:
        if not re.fullmatch(r"[0-9]+", content_length):
            raise CIMDError(ERR_INVALID_CONTENT_LENGTH)
        try:
            size = int(content_length)
        except ValueError as exc:
            raise CIMDError(ERR_INVALID_CONTENT_LENGTH) from exc
        if size > MAX_DOCUMENT_SIZE:
            raise CIMDError(ERR_DOCUMENT_TOO_LARGE)
    # Content-Length can be missing or describe compressed bytes.
    # Enforce the limit on the decoded body as well.
    body = bytearray()
    for chunk in response.iter_content(chunk_size=8192):
        if len(body) + len(chunk) > MAX_DOCUMENT_SIZE:
            raise CIMDError(ERR_DOCUMENT_TOO_LARGE)
        body.extend(chunk)
    try:
        return json.loads(body.decode("utf-8"))
    except ValueError as exc:
        raise CIMDError(ERR_INVALID_DOCUMENT) from exc


def fetch_metadata(client_id: str) -> CIMDMetadata:
    validate_client_id_url(client_id)
    sentry_sdk.metrics.count("sentry.oauth_cimd.fetch.attempt", 1)
    deadline = monotonic() + FETCH_TIMEOUT
    if not _fetch_slots.acquire(blocking=False):
        raise CIMDTransientError(ERR_DOCUMENT_UNAVAILABLE)
    connection = _FetchConnection()
    try:
        future = _fetch_executor.submit(_fetch_metadata, client_id, connection)
    except RuntimeError:
        _fetch_slots.release()
        raise
    future.add_done_callback(lambda _: _fetch_slots.release())
    try:
        return future.result(timeout=max(0, deadline - monotonic()))
    except TimeoutError as exc:
        connection.close(cancel=True)
        future.cancel()
        sentry_sdk.metrics.count(
            "sentry.oauth_cimd.fetch.timeout", 1, attributes={"reason": "deadline"}
        )
        raise CIMDTransientError(ERR_FETCH_TIMEOUT) from exc


def _fetch_metadata(client_id: str, connection: _FetchConnection) -> CIMDMetadata:
    try:
        with (
            observe_safe_connections(connection.track),
            SafeSession(max_retries=0) as session,
        ):
            # Connect directly through SafeSession's address-checking adapter.
            session.trust_env = False
            request = session.prepare_request(
                Request(
                    "GET",
                    client_id,
                    headers={"Accept": "application/json"},
                    hooks={"response": _check_response_status},
                )
            )
            if request.url != client_id:
                raise CIMDError(ERR_INVALID_CLIENT_ID_URL)
            with session.send(
                request,
                allow_redirects=False,
                timeout=FETCH_TIMEOUT,
                stream=True,
            ) as response:
                document = _read_metadata_document(response)
                return _validate_metadata(
                    client_id, document, response.headers.get("Cache-Control")
                )
    except RequestException as exc:
        # Requests wraps urllib3 read timeouts in ConnectionError while streaming.
        if isinstance(exc, Timeout) or any(isinstance(arg, ReadTimeoutError) for arg in exc.args):
            sentry_sdk.metrics.count(
                "sentry.oauth_cimd.fetch.timeout", 1, attributes={"reason": "network"}
            )
            raise CIMDTransientError(ERR_FETCH_TIMEOUT) from exc
        raise CIMDTransientError(ERR_FETCH_FAILED) from exc
    except RestrictedIPAddress as exc:
        raise CIMDError(ERR_RESTRICTED_ADDRESS) from exc
    finally:
        connection.close()
