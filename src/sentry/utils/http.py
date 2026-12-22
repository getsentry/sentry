from __future__ import annotations

from collections.abc import Callable, Collection, Generator, Iterator
from typing import TYPE_CHECKING, Any, NamedTuple, TypeGuard, overload
from urllib.parse import quote, unquote_plus, urljoin, urlparse

from django.conf import settings
from django.http import HttpRequest
from rest_framework.request import Request

from sentry import options

if TYPE_CHECKING:
    from sentry.models.project import Project

from ipaddress import ip_address, ip_interface, ip_network

# TODO(granian): Remove this and related code paths when we fully switch from uwsgi to granian
uwsgi: Any = None
try:
    import uwsgi
except ImportError:
    pass

# User-agent prefix set by the official Sentry MCP server (source of truth:
# getsentry/sentry-mcp). Used to attribute requests originating from the MCP.
MCP_USER_AGENT_PREFIX = "sentry-mcp/"

MCP_CLIENT_FAMILY_HEADER = "HTTP_X_SENTRY_MCP_CLIENT_FAMILY"

# Standardized client families the MCP buckets its callers into and forwards via
# X-Sentry-MCP-Client-Family (source of truth: client-family.ts in getsentry/sentry-mcp).
KNOWN_MCP_CLIENT_FAMILIES = frozenset(
    {"claude-code", "cursor", "copilot", "opencode", "claude", "codex"}
)
# Families older MCP versions sent, mapped to their current name. `claude-desktop` was
# assigned to every `Claude-User` request, which covers claude.ai, Desktop, mobile, and
# Claude routines alike, so it never identified Desktop specifically.
LEGACY_MCP_CLIENT_FAMILY_ALIASES: dict[str, str] = {"claude-desktop": "claude"}
MCP_CATCHALL_CLIENT_FAMILIES = frozenset({"other", "unknown"})

# Header Seer sets on the API calls it makes on a user's behalf. Shared so that
# every caller-attribution site keys off the same signal (see `sentry.api.client_kind`
# and `sentry.issues.action_log`).
SEER_REFERRER_HEADER = "HTTP_X_SEER_REFERRER"


class ParsedUriMatch(NamedTuple):
    scheme: str
    domain: str
    path: str


def absolute_uri(url: str | None = None, url_prefix: str | None = None) -> str:
    if url_prefix is None:
        url_prefix = options.get("system.url-prefix")
    if not url:
        return url_prefix
    parsed = urlparse(url)
    if parsed.hostname is not None:
        url_prefix = origin_from_url(url)
    return urljoin(url_prefix.rstrip("/") + "/", url.lstrip("/"))


def query_string(request: HttpRequest) -> str:
    qs = request.META.get("QUERY_STRING") or ""
    if qs:
        qs = f"?{qs}"
    return qs


# Query parameters whose values are left out of request URLs written to logs.
LOG_FILTERED_QUERY_PARAMS = frozenset(
    {
        "code",
        "state",
        "access_token",
        "refresh_token",
        "id_token",
        "client_secret",
        "oauth_token",
        "oauth_verifier",
    }
)


def absolute_uri_for_logging(request: HttpRequest | Request) -> str:
    """Return the request's absolute URL for logs.

    Values of LOG_FILTERED_QUERY_PARAMS are replaced; the rest of the query string is kept
    exactly as it was sent.
    """
    url = request.build_absolute_uri()
    base, _, query = url.partition("?")
    if not query:
        return url
    pieces = query.split("&")
    filtered = False
    for i, piece in enumerate(pieces):
        key = piece.partition("=")[0]
        if unquote_plus(key).lower() in LOG_FILTERED_QUERY_PARAMS:
            pieces[i] = f"{key}=[Filtered]"
            filtered = True
    if not filtered:
        return url
    return f"{base}?{'&'.join(pieces)}"


def create_redirect_url(request: HttpRequest, redirect_url: str) -> str:
    qs = query_string(request)
    return f"{redirect_url}{qs}"


@overload
def origin_from_url(url: str) -> str: ...


@overload
def origin_from_url(url: None) -> None: ...


def origin_from_url(url: str | None) -> str | None:
    if not url:
        return url
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def get_origins(project: Project | None = None) -> frozenset[str]:
    if not project:
        if settings.SENTRY_ALLOW_ORIGIN in ("*", None):
            result = ["*"]
        elif settings.SENTRY_ALLOW_ORIGIN:
            result = settings.SENTRY_ALLOW_ORIGIN.split(" ")
        else:
            result = []
    else:
        optval = project.get_option("sentry:origins", ["*"])
        if optval:
            result = optval
        else:
            result = []

    # lowercase and strip the trailing slash from all origin values
    # filter out empty values
    return frozenset(filter(bool, map(lambda x: (x or "").lower().rstrip("/"), result)))


def parse_uri_match(value: str) -> ParsedUriMatch:
    if "://" in value:
        scheme, value = value.split("://", 1)
    else:
        scheme = "*"

    if "/" in value:
        domain, path = value.split("/", 1)
    else:
        domain, path = value, "*"

    if ":" in domain:
        domain, port = value.split(":", 1)
    else:
        port = None

    # we need to coerce our unicode inputs into proper
    # idna/punycode encoded representation for normalization.
    domain = domain.encode("idna").decode()

    if port:
        domain = f"{domain}:{port}"

    return ParsedUriMatch(scheme, domain, path)


def is_valid_origin(
    origin: str | None, project: Project | None = None, allowed: Collection[str] | None = None
) -> bool:
    """
    Given an ``origin`` which matches a base URI (e.g. http://example.com)
    determine if a valid origin is present in the project settings.

    Origins may be defined in several ways:

    - http://domain.com[:port]: exact match for base URI (must include port)
    - *: allow any domain
    - *.domain.com: matches domain.com and all subdomains, on any port
    - domain.com: matches domain.com on any port
    - *:port: wildcard on hostname, but explicit match on port
    """
    if allowed is None:
        allowed = get_origins(project)

    if not allowed:
        return False

    if "*" in allowed:
        return True

    if not origin:
        return False

    # we always run a case insensitive check
    origin = origin.lower()

    # Fast check
    if origin in allowed:
        return True

    # XXX: In some cases origin might be localhost (or something similar) which causes a string value
    # of 'null' to be sent as the origin
    if origin == "null":
        return False

    parsed = urlparse(origin)

    if parsed.hostname is None:
        parsed_hostname = ""
    else:
        try:
            parsed_hostname = parsed.hostname.encode("idna").decode("utf-8")
        except UnicodeError:
            # We sometimes shove in some garbage input here, so just opting to ignore and carry on
            parsed_hostname = parsed.hostname

    if parsed.port:
        domain_matches: tuple[str, ...] = (
            "*",
            parsed_hostname,
            # Explicit hostname + port name
            "%s:%d" % (parsed_hostname, parsed.port),
            # Wildcard hostname with explicit port
            "*:%d" % parsed.port,
        )
    else:
        domain_matches = ("*", parsed_hostname)

    for value in allowed:
        try:
            bits = parse_uri_match(value)
        except UnicodeError:
            # We hit a bad uri, so ignore this value
            continue

        # scheme supports exact and any match
        if bits.scheme not in ("*", parsed.scheme):
            continue

        # domain supports exact, any, and prefix match
        if bits.domain[:2] == "*.":
            if parsed_hostname.endswith(bits.domain[1:]) or parsed_hostname == bits.domain[2:]:
                return True
            continue
        elif bits.domain not in domain_matches:
            continue

        # path supports exact, any, and suffix match (with or without *)
        path = bits.path
        if path == "*":
            return True
        if path.endswith("*"):
            path = path[:-1]
        if parsed.path.startswith(path):
            return True
    return False


def origin_from_request(request: HttpRequest) -> str | None:
    """
    Returns either the Origin or Referer value from the request headers,
    ignoring "null" Origins.
    """
    rv: str | None = request.META.get("HTTP_ORIGIN", "null")
    # In some situation, an Origin header may be the literal value
    # "null". This means that the Origin header was stripped for
    # privacy reasons, but we should ignore this value entirely.
    # Behavior is specified in RFC6454. In either case, we should
    # treat a "null" Origin as a nonexistent one and fallback to Referer.
    if rv in ("", "null"):
        rv = origin_from_url(request.META.get("HTTP_REFERER"))
    return rv


def is_credentialed_origin(origin: str | None) -> bool:
    """
    Whether a browser origin may make credentialed (cookie-bearing) requests.

    Trusted origins are the explicit ALLOWED_CREDENTIAL_ORIGINS, the base
    hostname, and direct subdomains of it that are a locality (e.g.
    us.sentry.io) or an organization. Deeper subdomains (e.g. a.b.sentry.io)
    and names in SENTRY_NON_APP_SUBDOMAINS are other services sharing the
    domain and are not trusted.
    """
    from sentry.types.cell import get_global_directory

    basehost = settings.SENTRY_BASE_HOSTNAME
    # A comma means several Origin headers were joined into one value, and that
    # value can still end with the base host. Browsers send exactly one origin.
    if not basehost or not origin or "," in origin:
        return False

    if origin in settings.ALLOWED_CREDENTIAL_ORIGINS:
        return True

    try:
        parsed = urlparse(origin)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    if parsed.scheme == "http" and urlparse(options.get("system.url-prefix")).scheme == "https":
        return False

    host = parsed.netloc
    if host == basehost:
        return True

    suffix = "." + basehost
    if not host.endswith(suffix):
        return False

    label = host[: -len(suffix)]
    if not label or "." in label:
        return False

    if get_global_directory().get_locality_by_name(label) is not None:
        return True

    return label not in settings.SENTRY_NON_APP_SUBDOMAINS


def is_mcp_request(request: HttpRequest | Request) -> bool:
    """
    Whether the request originated from the official Sentry MCP server, identified
    by its `sentry-mcp/` user-agent prefix.
    """
    return request.META.get("HTTP_USER_AGENT", "").startswith(MCP_USER_AGENT_PREFIX)


def get_mcp_client_family(request: HttpRequest | Request) -> str | None:
    """The client family (`claude-code`, `cursor`, ...) the MCP server declares for its caller.

    Returns None when the header is absent or the MCP bucketed the caller into a catch-all.
    Legacy family names are translated via `LEGACY_MCP_CLIENT_FAMILY_ALIASES`.
    A value outside `KNOWN_MCP_CLIENT_FAMILIES` is still returned: this set can lag
    client-family.ts upstream, so callers decide whether to log the unrecognized value.

    Declared by the client, so untrusted -- unlike `is_mcp_request`, which is derived.
    """
    family = request.META.get(MCP_CLIENT_FAMILY_HEADER, "").strip().lower()
    if not family or family in MCP_CATCHALL_CLIENT_FAMILIES:
        return None
    alias = LEGACY_MCP_CLIENT_FAMILY_ALIASES.get(family, family)
    return alias


def percent_encode(val: str) -> str:
    # see https://en.wikipedia.org/wiki/Percent-encoding
    return quote(val).replace("%7E", "~").replace("/", "%2F")


class _HttpRequestWithSubdomain(HttpRequest):
    """typing-only: to help with hinting for `.subdomain`"""

    subdomain: str


def is_using_customer_domain(request: HttpRequest) -> TypeGuard[_HttpRequestWithSubdomain]:
    return bool(hasattr(request, "subdomain") and request.subdomain)


def is_valid_ip(maybe_ip_str: str) -> bool:
    # Validate the string by attempting to pass it to the three built-in factory functions for
    # creating different types of ip address objects. If any of them succeeds, it's a valid IP. If
    # all three raise an error, it's not.
    for fn, kwargs in (
        (ip_address, {}),
        (ip_interface, {}),
        (ip_network, {"strict": False}),  # `strict: False` allows host bits
    ):
        try:
            fn(maybe_ip_str, **kwargs)
        except ValueError:
            pass
        else:
            return True

    return False


class BodyWithLength:
    """Wraps an HttpRequest with a __len__ so that the requests library does not assume length=0 in all cases"""

    def __init__(self, request: HttpRequest):
        self.request = request

    def __iter__(self) -> Iterator[bytes]:
        return iter(self.request)

    def __len__(self) -> int:
        return int(self.request.headers.get("Content-Length", "0"))

    def read(self, size: int | None = None) -> bytes:
        return self.request.read(size)


def request_body_stream(
    request: HttpRequest,
) -> bytes | Generator[bytes] | ChunkedEncodingDecoder | BodyWithLength | None:
    """
    Returns the request body in a form the requests library can send upstream.

    A body sent with a `Content-Length` comes back as `request.body`. Django reads a chunked body
    as empty, so that one is read from `wsgi.input` in whatever way the server needs.
    """
    if request.body:
        return request.body

    wsgi_input = request.META.get("wsgi.input")
    if "granian" in request.META.get("SERVER_SOFTWARE", "").lower():
        return wsgi_input

    # uwsgi and wsgiref will respectively raise an exception and hang when attempting to read wsgi.input while there's no body.
    # For now, support bodies only on PUT and POST requests when not using Granian.
    if request.method not in ("PUT", "POST"):
        return None

    if uwsgi:
        if request.headers.get("Transfer-Encoding", "").lower() == "chunked":

            def stream_generator() -> Generator[bytes]:
                while True:
                    chunk = uwsgi.chunked_read()
                    if not chunk:
                        break
                    yield chunk

            return stream_generator()

        return wsgi_input

    # wsgiref (dev/test server)
    if (
        hasattr(wsgi_input, "_read")
        and request.headers.get("Transfer-Encoding", "").lower() == "chunked"
    ):
        return ChunkedEncodingDecoder(wsgi_input._read)  # type: ignore[union-attr]

    # wsgiref and the request has been already proxied through control silo
    return BodyWithLength(request)


class ChunkedEncodingDecoder:
    """
    Wrapper around a read function that returns chunked transfer encoded data.
    Provides a file-like interface to the decoded data stream.
    This should only be needed in dev/test mode, when we need to manually decode wsgi.input.
    """

    def __init__(self, read: Callable[[int], bytes]):
        self._read = read
        self._done = False
        self._current_chunk_remaining = 0

    def read(self, size: int = -1) -> bytes:
        if self._done:
            return b""

        read = 0
        buffer: list[bytes] = []
        while size == -1 or read < size:
            if self._current_chunk_remaining == 0:
                # Read next chunk size line
                size_line = b""
                while not size_line.endswith(b"\r\n"):
                    byte = self._read(1)
                    if not byte:
                        self._done = True
                        return b"".join(buffer)
                    size_line += byte

                chunk_size = int(size_line.strip(), 16)
                if chunk_size == 0:
                    trail = self._read(2)
                    if trail != b"\r\n":
                        raise ValueError("Malformed chunk encoded stream")
                    self._done = True
                    return b"".join(buffer)

                self._current_chunk_remaining = chunk_size
            else:
                # Read (part of) next chunk
                to_read = (
                    min(self._current_chunk_remaining, size - read)
                    if size != -1
                    else self._current_chunk_remaining
                )
                chunk = self._read(to_read)
                if not chunk:
                    raise ValueError("Unexpected end of stream")
                buffer.append(chunk)
                read += len(chunk)
                self._current_chunk_remaining -= len(chunk)

                if self._current_chunk_remaining == 0:
                    trail = self._read(2)
                    if trail != b"\r\n":
                        raise ValueError("Malformed chunk encoded stream")

        return b"".join(buffer)
