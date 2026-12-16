"""Validation and retrieval of OAuth Client ID Metadata Documents."""

import re
from dataclasses import dataclass
from ipaddress import ip_address
from urllib.parse import SplitResult, unquote, urlsplit

from requests.exceptions import RequestException, Timeout

from sentry.exceptions import RestrictedIPAddress
from sentry.http import safe_urlopen
from sentry.utils import json

MAX_CLIENT_ID_LENGTH = 2048
# Match the storage limit for ApiGrant.redirect_uri.
MAX_REDIRECT_URI_LENGTH = 255
MAX_DOCUMENT_SIZE = 64 * 1024
FETCH_TIMEOUT = 5
SHARED_SECRET_AUTH_METHODS = ("client_secret_basic", "client_secret_post", "client_secret_jwt")
PRIVATE_JWK_MEMBERS = {"d", "p", "q", "dp", "dq", "qi", "oth", "k"}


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


def validate_client_id_url(client_id: str) -> None:
    if (
        not client_id
        or len(client_id) > MAX_CLIENT_ID_LENGTH
        or not client_id.isascii()
        or any(
            ord(character) <= 0x20 or character == "\\" or ord(character) == 0x7F
            for character in client_id
        )
    ):
        raise CIMDError("Invalid client ID URL")
    try:
        url = urlsplit(client_id)
        port = url.port
        decoded_path = unquote(url.path, errors="strict")
    except ValueError as exc:
        raise CIMDError("Invalid client ID URL") from exc
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or "#" in client_id
        or not url.path.startswith("/")
        or url.path == "/"
        or port == 0
        or re.search(r"%(?![0-9a-fA-F]{2})", url.path)
        or any(segment in (".", "..") for segment in decoded_path.split("/"))
    ):
        raise CIMDError("Invalid client ID URL")


def parse_cimd_redirect_uri(uri: object) -> SplitResult:
    if (
        not isinstance(uri, str)
        or not 0 < len(uri) <= MAX_REDIRECT_URI_LENGTH
        or any(
            character.isspace()
            or ord(character) < 0x20
            or 0x7F <= ord(character) <= 0x9F
            or character == "\\"
            for character in uri
        )
    ):
        raise CIMDError("Invalid redirect URIs")
    try:
        target = urlsplit(uri)
        port = target.port
    except ValueError as exc:
        raise CIMDError("Invalid redirect URIs") from exc
    if (
        not target.hostname
        or target.username is not None
        or target.password is not None
        or "#" in uri
        or port == 0
        or (target.scheme != "https" and not is_http_loopback(target))
    ):
        raise CIMDError("Invalid redirect URIs")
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
        raise CIMDError(f"Invalid {field}")
    return value


def _optional_string_list(document: dict[str, object], field: str) -> list[str] | None:
    if field not in document:
        return None
    values = document[field]
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise CIMDError(f"Invalid {field}")
    return values


def _validate_client_authentication(document: dict[str, object]) -> None:
    methods = _optional_string_list(document, "token_endpoint_auth_methods_supported")
    method = _optional_string(document, "token_endpoint_auth_method")
    if method in SHARED_SECRET_AUTH_METHODS or (
        methods is not None and any(value in SHARED_SECRET_AUTH_METHODS for value in methods)
    ):
        raise CIMDError("Unsupported client authentication")
    if methods is None:
        methods = ["none" if method is None else method]
    if "none" not in methods or (method is not None and method not in methods):
        raise CIMDError("Unsupported client authentication")

    algorithm = _optional_string(document, "token_endpoint_auth_signing_alg")
    algorithms = _optional_string_list(document, "token_endpoint_auth_signing_alg_values_supported")
    if algorithm is not None and algorithms is not None and algorithm not in algorithms:
        raise CIMDError("Inconsistent client authentication signing algorithms")

    if any(key in document for key in ("client_secret", "client_secret_expires_at")):
        raise CIMDError("Unsupported client credentials")
    jwks_uri = _optional_string(document, "jwks_uri")
    if jwks_uri is not None:
        try:
            uri = urlsplit(jwks_uri)
        except ValueError as exc:
            raise CIMDError("Invalid jwks_uri") from exc
        if uri.scheme not in ("http", "https") or not uri.hostname:
            raise CIMDError("Invalid jwks_uri")
    if "jwks" in document:
        jwks = document["jwks"]
        if jwks_uri is not None or not isinstance(jwks, dict):
            raise CIMDError("Unsupported client credentials")
        keys = jwks.get("keys")
        if not isinstance(keys, list) or any(
            not isinstance(key, dict) or PRIVATE_JWK_MEMBERS.intersection(key) for key in keys
        ):
            raise CIMDError("Invalid public JWKS")


def validate_metadata(
    client_id: str, document: object, cache_control: str | None = None
) -> CIMDMetadata:
    validate_client_id_url(client_id)
    if not isinstance(document, dict) or document.get("client_id") != client_id:
        raise CIMDError("Client ID mismatch")
    _validate_client_authentication(document)
    grant_types = _optional_string_list(document, "grant_types")
    if grant_types is not None and "authorization_code" not in grant_types:
        raise CIMDError("Unsupported grant types")
    response_types = _optional_string_list(document, "response_types")
    if response_types is not None and "code" not in response_types:
        raise CIMDError("Unsupported response types")
    redirects = _optional_string_list(document, "redirect_uris")
    if not redirects:
        raise CIMDError("Invalid redirect URIs")
    for uri in redirects:
        parse_cimd_redirect_uri(uri)
    name = document.get("client_name")
    # Match the storage limit for ApiApplication.name.
    if not isinstance(name, str) or not name.strip() or len(name) > 64:
        raise CIMDError("Invalid client name")
    return CIMDMetadata(
        client_id=client_id,
        client_name=name,
        redirect_uris=tuple(redirects),
        cache_control=cache_control,
    )


def fetch_metadata(client_id: str) -> CIMDMetadata:
    validate_client_id_url(client_id)
    try:
        response = safe_urlopen(
            client_id,
            method="GET",
            headers={"Accept": "application/json"},
            allow_redirects=False,
            timeout=FETCH_TIMEOUT,
            stream=True,
        )
        with response:
            if response.status_code in (408, 429) or 500 <= response.status_code < 600:
                raise CIMDTransientError("Client document temporarily unavailable")
            if response.status_code != 200:
                raise CIMDError("Client document returned an error")
            body = bytearray()
            for chunk in response.iter_content(chunk_size=8192):
                body.extend(chunk)
                if len(body) > MAX_DOCUMENT_SIZE:
                    raise CIMDError("Client document is too large")
            try:
                document = json.loads(body.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise CIMDError("Invalid client document") from exc
            return validate_metadata(client_id, document, response.headers.get("Cache-Control"))
    except Timeout as exc:
        raise CIMDTransientError("Client document fetch timed out") from exc
    except RequestException as exc:
        raise CIMDTransientError("Client document fetch failed") from exc
    except RestrictedIPAddress as exc:
        raise CIMDError("Client document points to a restricted address") from exc
