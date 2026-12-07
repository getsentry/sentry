"""Validation and retrieval of OAuth Client ID Metadata Documents."""

import hashlib
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from requests.exceptions import RequestException, Timeout

from sentry.exceptions import RestrictedIPAddress
from sentry.http import safe_urlopen
from sentry.models.apiapplication import ApiApplication, ApiApplicationStatus
from sentry.utils import json
from sentry.utils.cache import cache

# Keep URL identifiers within the unique index's byte limit.
MAX_CLIENT_ID_LENGTH = 512
MAX_DOCUMENT_SIZE = 64 * 1024
FETCH_TIMEOUT = 5
MIN_CACHE_TTL = 60
MAX_CACHE_TTL = 60 * 60


class CIMDError(Exception):
    """A client document cannot be used for an authorization request."""


class CIMDTransientError(CIMDError):
    """The document could not be retrieved right now."""


class CIMDClientIdMismatch(CIMDError):
    """A fetched document no longer identifies the URL used to retrieve it."""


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


def validate_metadata(
    client_id: str, document: object, cache_control: str | None = None
) -> CIMDMetadata:
    validate_client_id_url(client_id)
    if not isinstance(document, dict):
        raise CIMDError("Invalid client document")
    if document.get("client_id") != client_id:
        raise CIMDClientIdMismatch("Client ID mismatch")
    methods = document.get("token_endpoint_auth_methods_supported")
    method = document.get("token_endpoint_auth_method")
    if (methods is not None and methods != ["none"]) or (method is not None and method != "none"):
        raise CIMDError("Unsupported client authentication")
    if any(
        key in document for key in ("client_secret", "client_secret_expires_at", "jwks", "jwks_uri")
    ):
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
    # ApiGrant.redirect_uri is currently limited to 255 characters.
    if not all(
        isinstance(uri, str)
        and 0 < len(uri) <= 255
        and not any(ord(character) <= 0x20 or character == "\\" for character in uri)
        for uri in redirects
    ):
        raise CIMDError("Invalid redirect URIs")
    for uri in redirects:
        try:
            target = urlsplit(uri)
            target_port = target.port
        except ValueError as exc:
            raise CIMDError("Invalid redirect URIs") from exc
        if (
            not target.hostname
            or target.username is not None
            or target.password is not None
            or target.fragment
            or target_port == 0
            or (
                target.scheme != "https"
                and not (
                    target.scheme == "http" and target.hostname in ("localhost", "127.0.0.1", "::1")
                )
            )
        ):
            raise CIMDError("Invalid redirect URIs")
    name = document.get("client_name")
    if name is not None and (not isinstance(name, str) or len(name) > 64):
        raise CIMDError("Invalid client name")
    return CIMDMetadata(
        client_id=client_id,
        client_name=name or urlsplit(client_id).hostname or client_id,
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


def metadata_cache_ttl(cache_control: str | None) -> int | None:
    """Apply server cache directives within our freshness policy."""
    if cache_control:
        directives = [part.strip().lower() for part in cache_control.split(",")]
        if "no-store" in directives or "no-cache" in directives:
            return None
        for directive in directives:
            if directive.startswith("max-age="):
                try:
                    seconds = int(directive.removeprefix("max-age="))
                except ValueError:
                    break
                return max(MIN_CACHE_TTL, min(seconds, MAX_CACHE_TTL))
    return MIN_CACHE_TTL


def get_metadata(client_id: str) -> CIMDMetadata:
    """Return only previously validated metadata; never cache fetch failures."""
    validate_client_id_url(client_id)
    key = f"oauth:cimd:{hashlib.sha256(client_id.encode()).hexdigest()}"
    cached = cache.get(key)
    if isinstance(cached, CIMDMetadata) and cached.client_id == client_id:
        return cached
    metadata = fetch_metadata(client_id)
    ttl = metadata_cache_ttl(metadata.cache_control)
    if ttl is not None:
        cache.set(key, metadata, timeout=ttl)
    return metadata


def get_cimd_application(client_id: str) -> ApiApplication:
    """Materialize validated public-client metadata as an OAuth application."""
    try:
        metadata = get_metadata(client_id)
    except CIMDClientIdMismatch:
        # Blocking this application prevents any outstanding refresh token from being used.
        ApiApplication.objects.filter(cimd_url=client_id).update(
            status=ApiApplicationStatus.inactive
        )
        raise
    application, created = ApiApplication.objects.get_or_create(
        cimd_url=client_id,
        defaults={
            "name": metadata.client_name,
            "redirect_uris": "\n".join(metadata.redirect_uris),
            "client_secret": None,
            "version": 1,
        },
    )
    if not created:
        changes = {}
        if application.name != metadata.client_name:
            changes["name"] = metadata.client_name
        redirect_uris = "\n".join(metadata.redirect_uris)
        if application.redirect_uris != redirect_uris:
            changes["redirect_uris"] = redirect_uris
        if changes:
            application.update(**changes)
            for field, value in changes.items():
                setattr(application, field, value)
    return application
