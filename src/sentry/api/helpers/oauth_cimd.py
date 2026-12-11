"""Validation and retrieval of OAuth Client ID Metadata Documents."""

from dataclasses import dataclass
from urllib.parse import SplitResult, unquote, urlsplit

from requests.exceptions import RequestException, Timeout

from sentry.exceptions import RestrictedIPAddress
from sentry.http import safe_urlopen
from sentry.utils import json

# Match the storage limit for ApiApplication.client_id.
MAX_CLIENT_ID_LENGTH = 255
# Match the storage limit for ApiGrant.redirect_uri.
MAX_REDIRECT_URI_LENGTH = 255
MAX_DOCUMENT_SIZE = 64 * 1024
FETCH_TIMEOUT = 5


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
        or any(ord(character) <= 0x20 or character == "\\" for character in client_id)
    ):
        raise CIMDError("Invalid client ID URL")
    try:
        url = urlsplit(client_id)
        port = url.port
    except ValueError as exc:
        raise CIMDError("Invalid client ID URL") from exc
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.fragment
        or url.query
        or not url.path.startswith("/")
        or url.path == "/"
        or port == 0
        or any(part in (".", "..") for part in unquote(url.path).split("/"))
    ):
        raise CIMDError("Invalid client ID URL")


def parse_cimd_redirect_uri(uri: object) -> SplitResult:
    if (
        not isinstance(uri, str)
        or not 0 < len(uri) <= MAX_REDIRECT_URI_LENGTH
        or any(
            character.isspace() or ord(character) < 0x20 or character == "\\" for character in uri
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
    return uri.scheme == "http" and uri.hostname in ("localhost", "127.0.0.1", "::1")


def validate_metadata(
    client_id: str, document: object, cache_control: str | None = None
) -> CIMDMetadata:
    validate_client_id_url(client_id)
    if not isinstance(document, dict) or document.get("client_id") != client_id:
        raise CIMDError("Client ID mismatch")
    methods = document.get("token_endpoint_auth_methods_supported")
    method = document.get("token_endpoint_auth_method")
    if methods is not None and (
        not isinstance(methods, list)
        or "none" not in methods
        or any(value not in ("none", "private_key_jwt") for value in methods)
    ):
        raise CIMDError("Unsupported client authentication")
    if method is not None and (
        method not in ("none", "private_key_jwt")
        or (methods is None and method != "none")
        or (methods is not None and method not in methods)
    ):
        raise CIMDError("Unsupported client authentication")
    if any(key in document for key in ("client_secret", "client_secret_expires_at")):
        raise CIMDError("Unsupported client credentials")
    if "jwks" in document and "jwks_uri" in document:
        raise CIMDError("Unsupported client credentials")
    grant_types = document.get("grant_types")
    if grant_types is not None and (
        not isinstance(grant_types, list) or "authorization_code" not in grant_types
    ):
        raise CIMDError("Unsupported grant types")
    response_types = document.get("response_types")
    if response_types is not None and (
        not isinstance(response_types, list) or "code" not in response_types
    ):
        raise CIMDError("Unsupported response types")
    redirects = document.get("redirect_uris")
    if not isinstance(redirects, list) or not redirects or len(redirects) > 20:
        raise CIMDError("Invalid redirect URIs")
    for uri in redirects:
        parse_cimd_redirect_uri(uri)
    if "client_name" in document:
        name = document["client_name"]
        if not isinstance(name, str) or not 0 < len(name) <= 64:
            raise CIMDError("Invalid client name")
    else:
        name = ""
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
            if response.status_code != 200:
                raise CIMDError("Client document returned an error")
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json" and not (
                content_type.startswith("application/") and content_type.endswith("+json")
            ):
                raise CIMDError("Client document is not JSON")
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
