from __future__ import annotations

import re
import time
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sentry.dependency_health.classify import MAX_HOST_LENGTH
from sentry.dependency_health.client_classes import client_class_for
from sentry.dependency_health.collect import (
    BatchCounts,
    age_skip_reason,
    collect_config,
    count_flusher,
)
from sentry.dependency_health.dependencies import match_dependency
from sentry.dependency_health.keys import bucket_key, bucket_start, count_field
from sentry.dependency_health.outcomes import Outcome
from sentry.utils.safe import get_path

if TYPE_CHECKING:
    from sentry.services.eventstore.models import GroupEvent


@dataclass(frozen=True)
class ErrorMatcher:
    """Which HTTP client errors mean a call failed, and how to find the host in their message."""

    platform: str
    # None matches any module. Ruby puts the namespace in the type, so it doesn't need one.
    module: str | None
    types: frozenset[str]
    # Must have a `host` group. We don't count messages it doesn't match.
    host_pattern: re.Pattern[str]


# urllib3 puts the pool repr in its messages, and requests reuses them.
_URLLIB3_HOST = re.compile(r"host='(?P<host>[^']+)'")
# When retries give up, the message holds the last cause. Only count failures to connect or get
# a reply. A ResponseError (too many 429s), SSLError or ProxyError is the caller's problem. Without
# retries, a reset or closed connection has no host in its message, so we can't count it.
_URLLIB3_CONNECT_FAILURE = re.compile(
    r"host='(?P<host>[^']+)'.*\(Caused by (?:"
    r"(?:NewConnectionError|ConnectTimeoutError|ReadTimeoutError|NameResolutionError)\("
    r"|ProtocolError\('Connection aborted\.', (?:ConnectionResetError|RemoteDisconnected)\()",
    re.DOTALL,
)
# Skip any user info, so `https://key:secret@host/` still gives the host.
_URL_HOST = r"https?://(?:[^/@?#\s]*@)?(?P<host>[^/:?#'\s]+)"
_RUBY_CONNECT_HOST = re.compile(r"Failed to open TCP connection to (?P<host>[^\s:]+):\d+")

# Don't use breadcrumbs or the event's request URL. SDKs only add an http breadcrumb after a
# response comes back, and the request is the app's own incoming one. httpx connect errors and
# vendor SDK errors (openai, stripe, ...) aren't listed because their messages don't name a host.
ERROR_MATCHERS: tuple[ErrorMatcher, ...] = (
    ErrorMatcher(
        platform="python",
        module="requests.exceptions",
        types=frozenset({"ConnectionError", "ConnectTimeout"}),
        host_pattern=_URLLIB3_CONNECT_FAILURE,
    ),
    ErrorMatcher(
        platform="python",
        module="urllib3.exceptions",
        types=frozenset({"MaxRetryError"}),
        host_pattern=_URLLIB3_CONNECT_FAILURE,
    ),
    # Without retries a read timeout is raised directly, so its message has no cause.
    ErrorMatcher(
        platform="python",
        module="requests.exceptions",
        types=frozenset({"ReadTimeout"}),
        host_pattern=_URLLIB3_HOST,
    ),
    ErrorMatcher(
        platform="python",
        module="urllib3.exceptions",
        types=frozenset({"ReadTimeoutError"}),
        host_pattern=_URLLIB3_HOST,
    ),
    # From raise_for_status(). A 4xx is the caller's fault, so only match 5xx.
    ErrorMatcher(
        platform="python",
        module="requests.exceptions",
        types=frozenset({"HTTPError"}),
        host_pattern=re.compile(rf"\A5\d\d Server Error: .*? for url: {_URL_HOST}"),
    ),
    ErrorMatcher(
        platform="python",
        module="httpx",
        types=frozenset({"HTTPStatusError"}),
        host_pattern=re.compile(rf"\AServer error '5\d\d [^']*' for url '{_URL_HOST}"),
    ),
    # Ruby's net/http, which Faraday wraps with the same message.
    ErrorMatcher(
        platform="ruby",
        module=None,
        types=frozenset(
            {
                "Errno::ECONNREFUSED",
                "Errno::ECONNRESET",
                "Errno::EHOSTUNREACH",
                "Errno::ETIMEDOUT",
                "Faraday::ConnectionFailed",
                "Net::OpenTimeout",
                "SocketError",
            }
        ),
        host_pattern=_RUBY_CONNECT_HOST,
    ),
)


def _matchers_by_type() -> dict[tuple[str, str], list[ErrorMatcher]]:
    by_type: dict[tuple[str, str], list[ErrorMatcher]] = {}
    for matcher in ERROR_MATCHERS:
        for exc_type in matcher.types:
            by_type.setdefault((matcher.platform, exc_type), []).append(matcher)
    return by_type


_MATCHERS_BY_TYPE = _matchers_by_type()


def failed_host(platform: str, exceptions: Iterable[Mapping[str, object]]) -> str | None:
    """Find the host a failed HTTP call went to, from the first exception that names one."""
    for exception in exceptions:
        exc_type = exception.get("type")
        value = exception.get("value")
        if not isinstance(exc_type, str) or not isinstance(value, str):
            continue
        for matcher in _MATCHERS_BY_TYPE.get((platform, exc_type), ()):
            if matcher.module is not None and exception.get("module") != matcher.module:
                continue
            m = matcher.host_pattern.search(value)
            if m is not None and len(m["host"]) <= MAX_HOST_LENGTH:
                return m["host"].rstrip(".").lower()
    return None


def count_error_event(event: GroupEvent) -> None:
    """Count an error event for a failed call to a listed dependency."""
    config = collect_config()
    if config is None or not config.includes(event.project.organization_id):
        return
    platform = event.platform
    if not platform:
        return
    client_class = client_class_for(get_path(event.data, "sdk", "name"), platform)
    if client_class is None:
        return
    exceptions = get_path(event.data, "exception", "values", filter=True) or ()
    host = failed_host(platform, exceptions)
    dependency = match_dependency(host) if host else None
    if dependency is None:
        return

    timestamp = event.datetime.timestamp()
    age_skip = age_skip_reason(timestamp, time.time())
    if age_skip is not None:
        count_flusher.add(BatchCounts(skipped=Counter({age_skip: 1})), config)
        return
    bucket = bucket_start(timestamp, config.window_seconds)
    key = bucket_key(config.window_seconds, client_class.name, dependency, bucket)
    field = count_field(event.project.organization_id, event.project_id, Outcome.ERROR_EVENT, 1)
    # Let the flush thread write it so post_process never waits on Redis.
    count_flusher.add(BatchCounts(fields=Counter({(key, field): 1})), config)
