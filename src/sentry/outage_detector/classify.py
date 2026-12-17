from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlsplit

from sentry.outage_detector.client_classes import ClientClass, client_class_for
from sentry.outage_detector.dependencies import match_dependency
from sentry.outage_detector.outcomes import Outcome, outcome_for_status, weight_class


@dataclass(frozen=True)
class SpanCall:
    url: str | None
    status_code: int | None
    sdk_name: str | None
    platform: str | None
    origin: str | None
    client_sample_rate: float | None
    server_sample_rate: float | None


@dataclass(frozen=True)
class ClassifiedCall:
    dependency: str
    client_class: ClientClass
    outcome: Outcome
    weight: int


MAX_HOST_LENGTH = 253


class SkipReason(StrEnum):
    TOO_OLD = "too_old"
    FUTURE = "future"
    NO_URL = "no_url"
    UNLISTED_PLATFORM = "unlisted_platform"
    # SDKs we don't list only get a class from the platform.
    UNLISTED_SDK_NO_PLATFORM = "unlisted_sdk_no_platform"
    NO_SDK_OR_PLATFORM = "no_sdk_or_platform"
    NOT_LISTED = "not_listed"
    BOTO3_PARENT = "boto3_parent"
    CANCELLED = "cancelled"
    SCRUBBED_STATUS = "scrubbed_status"


def host_from_url(url: str) -> str | None:
    """The lowercase host of an absolute URL, or of a URL that starts with its host."""
    try:
        parts = urlsplit(url)
        # Some SDKs send url.full without a scheme, like `api.stripe.com/v1/charges`.
        if (
            not parts.netloc
            and url[:1] not in "/?#"
            and not url[len(parts.scheme) :].startswith("://")
        ):
            parts = urlsplit("//" + url)
        host = (parts.hostname or "").rstrip(".")
    except ValueError:
        return None
    # No real hostname is longer, and matching walks the host, so don't let senders make it slow.
    return host if 0 < len(host) <= MAX_HOST_LENGTH else None


def classify_span(call: SpanCall) -> ClassifiedCall | SkipReason:
    """What to count for an HTTP client span, or why it isn't a call to a listed dependency."""
    if call.url is None:
        return SkipReason.NO_URL
    client_class = client_class_for(call.sdk_name, call.platform, call.origin)
    if client_class is None:
        if call.platform:
            return SkipReason.UNLISTED_PLATFORM
        if call.sdk_name:
            return SkipReason.UNLISTED_SDK_NO_PLATFORM
        return SkipReason.NO_SDK_OR_PLATFORM
    host = host_from_url(call.url)
    dependency = match_dependency(host) if host is not None else None
    if dependency is None:
        return SkipReason.NOT_LISTED
    return ClassifiedCall(
        dependency=dependency,
        client_class=client_class,
        outcome=outcome_for_status(call.status_code),
        weight=weight_class(call.client_sample_rate, call.server_sample_rate),
    )
