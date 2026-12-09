"""Functions for making span data compatible with the old event processing pipeline.

This is only necessary for logic that is shared between the event processing pipeline and the span processing pipeline,
and thus cannot (yet) be refactored to use the new span schema.
"""

import logging
import uuid
from typing import Any, cast
from urllib.parse import parse_qsl

from sentry_conventions.attributes import ATTRIBUTE_METADATA, ATTRIBUTE_NAMES, AttributeType
from sentry_kafka_schemas.schema_types.ingest_spans_v1 import SpanEvent

from sentry.spans.consumers.process_segments.types import (
    Attribute,
    CompatibleSpan,
    attribute_value,
    get_attribute_from_span,
    get_span_op,
)
from sentry.utils import json, metrics
from sentry.utils.dates import to_datetime

logger = logging.getLogger("issue_detection.shim_event_creation")

FALSY_ATTRIBUTE_VALUE_ALLOWLIST = (False, 0)


# Limit our mismatch logs to 1 per attribute/SDK pair in each replica
ATTRIBUTE_TYPE_MISMATCHES_LOGGED: set[str] = set()


# Catch-all prefix for request headers which don't have their own dedicated attribute
REQUEST_HEADER_ATTRIBUTE_PREFIX = ATTRIBUTE_NAMES.HTTP_REQUEST_HEADER_KEY.removesuffix("<key>")

# The transaction's original `tags`, serialized by Relay when it converts a transaction into a
# segment. This is the only lossless source for them; Relay also flattens tags into the segment
# span's attributes, but drops any tag whose key collides with a trace context `data` key.
# TODO: Add this to sentry-conventions as `ATTRIBUTE_NAMES.SENTRY_EVENT_SERIALIZED_TAGS`.
SENTRY_EVENT_SERIALIZED_TAGS = "sentry.event.serialized_tags"

TOP_LEVEL_FIELDS_BY_ATTRIBUTE_NAME = {
    ATTRIBUTE_NAMES.SENTRY_SEGMENT_NAME: "transaction",
    ATTRIBUTE_NAMES.SENTRY_RELEASE: "release",
    ATTRIBUTE_NAMES.SENTRY_DIST: "dist",
    ATTRIBUTE_NAMES.SENTRY_ENVIRONMENT: "environment",
    ATTRIBUTE_NAMES.SENTRY_PLATFORM: "platform",
    ATTRIBUTE_NAMES.SENTRY_EVENT_SERIALIZED_CONTEXTS: "contexts",
    ATTRIBUTE_NAMES.SENTRY_EVENT_SERIALIZED_EXTRA: "extra",
    ATTRIBUTE_NAMES.SENTRY_EVENT_SERIALIZED_BREADCRUMBS: "breadcrumbs",
    # TODO: Replace with `ATTRIBUTE_NAMES.SENTRY_EVENT_SERIALIZED_TAGS` once that's been added to
    # sentry-conventions
    SENTRY_EVENT_SERIALIZED_TAGS: "tags",
}

# A few of these have multiple entries per field, because which one of these attributes we get is
# SDK-dependent. (The `resource`-prefixed ones are from OTel, while the ones without it are us.)
# They're listed in reverse priority order, with successively-higher-priority attributes overwriting
# lower-priority ones if they have a value.
CONTEXT_FIELDS_BY_ATTRIBUTE_NAME: dict[str, dict[str, str]] = {
    "browser": {
        ATTRIBUTE_NAMES.BROWSER_NAME: "name",
        ATTRIBUTE_NAMES.BROWSER_VERSION: "version",
    },
    "os": {
        f"resource.{ATTRIBUTE_NAMES.OS_NAME}": "name",
        ATTRIBUTE_NAMES.OS_NAME: "name",
        f"resource.{ATTRIBUTE_NAMES.OS_VERSION}": "version",
        ATTRIBUTE_NAMES.OS_VERSION: "version",
        ATTRIBUTE_NAMES.OS_ROOTED: "rooted",
    },
    "device": {
        ATTRIBUTE_NAMES.DEVICE_FAMILY: "family",
        ATTRIBUTE_NAMES.DEVICE_MODEL: "model",
        ATTRIBUTE_NAMES.DEVICE_BRAND: "brand",
        ATTRIBUTE_NAMES.DEVICE_NAME: "name",
    },
    "runtime": {
        f"resource.{ATTRIBUTE_NAMES.PROCESS_RUNTIME_NAME}": "name",
        ATTRIBUTE_NAMES.PROCESS_RUNTIME_NAME: "name",
        f"resource.{ATTRIBUTE_NAMES.PROCESS_RUNTIME_VERSION}": "version",
        ATTRIBUTE_NAMES.PROCESS_RUNTIME_VERSION: "version",
    },
    "profile": {
        ATTRIBUTE_NAMES.SENTRY_PROFILE_ID: "profile_id",
    },
}

USER_FIELDS_BY_ATTRIBUTE_NAME = {
    ATTRIBUTE_NAMES.USER_ID: "id",
    ATTRIBUTE_NAMES.USER_EMAIL: "email",
    ATTRIBUTE_NAMES.USER_NAME: "username",
    ATTRIBUTE_NAMES.USER_IP_ADDRESS: "ip_address",
}
GEO_FIELDS_BY_ATTRIBUTE_NAME = {
    ATTRIBUTE_NAMES.USER_GEO_CITY: "city",
    ATTRIBUTE_NAMES.USER_GEO_COUNTRY_CODE: "country_code",
    ATTRIBUTE_NAMES.USER_GEO_REGION: "region",
    ATTRIBUTE_NAMES.USER_GEO_SUBDIVISION: "subdivision",
}

SDK_FIELDS_BY_ATTRIBUTE_NAME = {
    ATTRIBUTE_NAMES.SENTRY_SDK_NAME: "name",
    ATTRIBUTE_NAMES.SENTRY_SDK_VERSION: "version",
    ATTRIBUTE_NAMES.SENTRY_SDK_INTEGRATIONS: "integrations",
}

# As with the `contexts` map above, there are multiple entries per field/header here because SDKs
# send request data in multiple formats. As before, entries are listed in reverse priority order so
# the highest-priority one that has a value wins.
REQUEST_FIELDS_BY_ATTRIBUTE_NAME = {
    ATTRIBUTE_NAMES.URL_TEMPLATE: "url",
    ATTRIBUTE_NAMES.HTTP_ROUTE: "url",
    ATTRIBUTE_NAMES.URL_PATH: "url",
    "sentry.transaction.method": "method",
    ATTRIBUTE_NAMES.HTTP_REQUEST_METHOD: "method",
    ATTRIBUTE_NAMES.URL_QUERY: "query_string",
    ATTRIBUTE_NAMES.HTTP_REQUEST_BODY_DATA: "data",
}
REQUEST_HEADERS_BY_ATTRIBUTE_NAME = {
    "http.user_agent": "user-agent",
    ATTRIBUTE_NAMES.USER_AGENT_ORIGINAL: "user-agent",
}
REQUEST_URL_PARTS_BY_ATTRIBUTE_NAME = {
    ATTRIBUTE_NAMES.URL_SCHEME: "scheme",
    ATTRIBUTE_NAMES.URL_DOMAIN: "host",
    ATTRIBUTE_NAMES.SERVER_ADDRESS: "host",
    ATTRIBUTE_NAMES.URL_PATH: "path",
    ATTRIBUTE_NAMES.URL_PORT: "port",
    ATTRIBUTE_NAMES.SERVER_PORT: "port",
}

SPAN_SENTRY_TAGS_FIELDS_BY_ATTRIBUTE_NAME = {
    ATTRIBUTE_NAMES.SENTRY_NORMALIZED_DESCRIPTION: "description",
    ATTRIBUTE_NAMES.SENTRY_ENVIRONMENT: "environment",
    ATTRIBUTE_NAMES.SENTRY_PLATFORM: "platform",
    ATTRIBUTE_NAMES.SENTRY_RELEASE: "release",
    ATTRIBUTE_NAMES.SENTRY_SDK_NAME: "sdk.name",
    "sentry.system": "system",
}

KNOWN_NON_TAG_ATTRIBUTE_PREFIXES = frozenset(
    {"sentry.", "user.", "browser.web_vital.", REQUEST_HEADER_ATTRIBUTE_PREFIX}
)
KNOWN_NON_TAG_ATTRIBUTES = frozenset().union(
    TOP_LEVEL_FIELDS_BY_ATTRIBUTE_NAME.keys(),
    USER_FIELDS_BY_ATTRIBUTE_NAME.keys(),
    GEO_FIELDS_BY_ATTRIBUTE_NAME.keys(),
    SDK_FIELDS_BY_ATTRIBUTE_NAME.keys(),
    REQUEST_FIELDS_BY_ATTRIBUTE_NAME.keys(),
    REQUEST_HEADERS_BY_ATTRIBUTE_NAME.keys(),
    REQUEST_URL_PARTS_BY_ATTRIBUTE_NAME.keys(),
    SPAN_SENTRY_TAGS_FIELDS_BY_ATTRIBUTE_NAME.keys(),
    *(inner_dict.keys() for inner_dict in CONTEXT_FIELDS_BY_ATTRIBUTE_NAME.values()),
)


def make_compatible(span: SpanEvent) -> CompatibleSpan:
    # Creates attributes for EAP spans that are required by logic shared with the
    # event pipeline.
    #
    # Spans in the transaction event protocol had a different schema
    # compared to raw spans on the EAP topic. This function adds the missing
    # attributes to the spans to make them compatible with the event pipeline
    # logic.
    sentry_tags = _extract_attribute_values(span, SPAN_SENTRY_TAGS_FIELDS_BY_ATTRIBUTE_NAME)

    ret = cast(
        "CompatibleSpan",
        {
            **span,
            "sentry_tags": {key: str(value) for key, value in sentry_tags.items()},
            "op": get_span_op(span),
            "exclusive_time": attribute_value(span, "sentry.exclusive_time_ms"),
        },
    )

    return ret


def _get_attribute_value_as_expected_type_if_possible(
    span: CompatibleSpan | SpanEvent, attribute_name: str
) -> Any | None:
    """
    Get the given attribute's value from the span, normalizing it to the expected type, if any (and
    if possible to be done easily). Values which are obviously the wrong type and can't be converted
    easily are dropped and None is returned instead. None is also returned for missing attributes
    and disallowed falsy values.

    Note: This is not meant as a substitute for full event validation and normalization - nested
    types aren't checked, for example - but rather is intended as a quick and dirty way to prevent
    easy-to-anticipate validation errors. Also not meant to cover every numerical conversion case,
    as might be needed for detector business logic. (See `get_numeric_value_from_span` in
    `issue_detection/detectors/utils.py` for that use case. If the mismatch metric/logs show us
    hitting cases where we'd need that, we can consider pulling that logic into this helper.)
    """
    attribute_dict = get_attribute_from_span(span, attribute_name)
    if not attribute_dict:
        return None

    value = attribute_dict.get("value")

    if not value and value not in FALSY_ATTRIBUTE_VALUE_ALLOWLIST:
        return None

    if attribute_name not in ATTRIBUTE_METADATA:  # Attribute not in `sentry_conventions`
        return value

    # The type specified in the attribute payload, verified by Relay to match the value
    declared_type = attribute_dict.get("type")
    # What `sentry_conventions` expects for this attribute
    expected_type = ATTRIBUTE_METADATA[attribute_name].type

    # Happy paths - return the value as is. (Note that we don't check inside arrays - validation can
    # handle that.)
    if (
        expected_type == AttributeType.ANY
        or declared_type == expected_type.value
        or (declared_type == "array" and expected_type.name.endswith("ARRAY"))
    ):
        return value

    # Convert the most obvious/easy cases
    if expected_type == AttributeType.STRING:
        return str(value)
    elif (
        expected_type == AttributeType.DOUBLE
        and isinstance(value, int)
        # Bools are technically ints, but we don't want them here
        and not isinstance(value, bool)
    ):
        return float(value)

    # If all else fails, track the mismatch so we can fix what SDKs are sending us, if possible,
    # and/or do more extensive conversion above. (We see a *ton* of span buffer traffic, so in each
    # deployed replica we only log one mismatch per attribute/SDK pair, so a rogue SDK doesn't bog
    # us down logging a million of the same mismatch.)
    sdk_name = attribute_value(span, ATTRIBUTE_NAMES.SENTRY_SDK_NAME)
    sdk_version = attribute_value(span, ATTRIBUTE_NAMES.SENTRY_SDK_VERSION)
    logging_key = f"{attribute_name}:{sdk_name}:{sdk_version}"

    metrics.incr(
        "issue_detection.shim_event.attribute_value_with_unexpected_type",
        tags={"declared_type": declared_type, "expected_type": expected_type.value},
    )
    if logging_key not in ATTRIBUTE_TYPE_MISMATCHES_LOGGED:
        ATTRIBUTE_TYPE_MISMATCHES_LOGGED.add(logging_key)
        logger.warning(
            "attribute_value_with_unexpected_type",
            extra={
                "span_id": span["span_id"],
                "attribute_name": attribute_name,
                "incoming_type": declared_type,
                "expected_type": expected_type.value,
                "sdk_name": sdk_name,
                "sdk_version": sdk_version,
            },
        )

    return None


def _extract_attribute_values(
    segment_span: CompatibleSpan | SpanEvent, attribute_to_field_map: dict[str, str]
) -> dict[str, Any]:
    """
    Pull data from the segment span's attributes for every field in the given map.

    Returns a dict of all non-null, non-empty values found, keyed by event field name. Also attempts
    to reinflate known JSON values.
    """
    values_by_field_name = {}

    for attribute_name, field_name in attribute_to_field_map.items():
        value = _get_attribute_value_as_expected_type_if_possible(segment_span, attribute_name)
        if value is None:
            continue

        if attribute_name.startswith("sentry.event.serialized_"):
            try:
                value = json.loads(value)
            except Exception:
                logger.exception(
                    f"Failed to parse serialized '{field_name}' attribute for shim transaction event",
                    extra={"span_id": segment_span["span_id"]},
                )
                continue

        values_by_field_name[field_name] = value

    return values_by_field_name


def _is_tag_like_attribute(key: str, attribute: Attribute) -> bool:
    """
    Decide whether a segment span attribute should be included in the event's `tags` value.
    """
    # Insurance - in practice attributes should never be malformed in this way
    if "value" not in attribute:
        return False  # type: ignore[unreachable]

    # Tags are always strings, so anything that's not doesn't belong in `tags`. This is also an easy
    # way to exclude measurement attributes, since they always come through as floats.
    if attribute.get("type") != "string":
        return False

    # Attributes we recognize as ones whose data will end up elsewhere in the event
    if key in KNOWN_NON_TAG_ATTRIBUTES or any(
        key.startswith(prefix) for prefix in KNOWN_NON_TAG_ATTRIBUTE_PREFIXES
    ):
        return False

    # Everything else is kept as a tag
    return True


def _get_event_tags(
    segment_span: CompatibleSpan, existing_tags_dict: dict[str, Any] | None
) -> list[list[str]]:
    """
    Build the transaction event's `tags` value from an existing tags dictionary or from data in the
    segment span.

    If an existing `tags` value is provided, just performs normalization. If not, collects all
    unrecognized, string-valued attributes and normalizes their values.
    """
    attributes = segment_span.get("attributes") or {}
    tags = existing_tags_dict or {
        key: attribute.get("value")
        for key, attribute in attributes.items()
        if attribute and _is_tag_like_attribute(key, attribute)
    }

    # Our processing pipeline expects tags to be a list of key-value pairs, each one itself
    # formatted as a list (`[[<key1>, <value1>], [<key2>, <value2>], ...]`) rather than a dict.
    return [[key, str(value)] for key, value in tags.items() if value is not None]


def _get_event_contexts(
    segment_span: CompatibleSpan, existing_context_data: dict[str, Any] | None
) -> dict[str, Any]:
    """
    Build the transaction event's `contexts` value from data in the segment span.

    If existing context data is provided, and a given context type is included, uses that value
    rather than rederiving one.
    """
    contexts = existing_context_data or {}

    # Reconstruct `contexts` entries we're missing
    for context_name, sub_fields_by_attribute_name in CONTEXT_FIELDS_BY_ATTRIBUTE_NAME.items():
        if context_name in contexts:
            continue

        context = _extract_attribute_values(segment_span, sub_fields_by_attribute_name)
        if context:
            contexts[context_name] = {"type": context_name, **context}

    # This is not included in the loop above because Relay excludes it from the serialized context
    # value and because its values mostly come directly from the segment span rather than from
    # attributes, so it can't use either of the loop's branches.
    contexts["trace"] = {
        "trace_id": segment_span["trace_id"],
        "span_id": segment_span["span_id"],
        "op": attribute_value(segment_span, "sentry.transaction.op"),
        "hash": segment_span["hash"],
        "type": "trace",
    }

    return contexts


def _get_event_user(segment_span: CompatibleSpan) -> dict[str, Any] | None:
    """
    Rebuild the event's `user` entry from the `user.*` attributes on the segment span.
    """
    user_data = _extract_attribute_values(segment_span, USER_FIELDS_BY_ATTRIBUTE_NAME)
    geo_data = _extract_attribute_values(segment_span, GEO_FIELDS_BY_ATTRIBUTE_NAME)

    if not user_data and not geo_data:
        return None

    if geo_data:
        user_data["geo"] = geo_data

    if "id" in user_data:
        user_data["id"] = str(user_data["id"])

    return user_data


def _reconstruct_url(segment_span: CompatibleSpan) -> str | None:
    """
    Rebuild the request URL from parts, if possible. Useful for spans like those sent by OTel SDKs,
    which send URL parts but no full URL.
    """
    url_data = _extract_attribute_values(segment_span, REQUEST_URL_PARTS_BY_ATTRIBUTE_NAME)

    scheme = url_data.get("scheme", "http")
    host = url_data.get("host")
    port = url_data.get("port")
    path = url_data.get("path", "/")

    if not host or not isinstance(host, str):
        return None

    # Add brackets to unbracketed IPv6-like values
    if host.count(":") > 1 and not host.startswith("["):
        host = f"[{host}]"

    # Include the port if it's something other than the default for the scheme. Wrapped in a
    # `try-except` in case the port value is something bogus and un-int-able.
    try:
        if port and int(port) != (443 if scheme == "https" else 80):
            host = f"{host}:{port}"
    except Exception:
        pass

    # Ensure path has a leading slash
    if path and not str(path).startswith("/"):
        path = f"/{path}"

    return f"{scheme}://{host}{path}"


def _get_request_headers(segment_span: CompatibleSpan) -> list[list[str]]:
    """
    Build the request's `headers` value from the segment span's `http.request.header.<name>`
    attributes, plus any headers which have their own dedicated attributes.
    """
    attributes = segment_span.get("attributes") or {}
    headers = []

    # Handle headers which have their own, dedicated attribute names
    header_data = _extract_attribute_values(segment_span, REQUEST_HEADERS_BY_ATTRIBUTE_NAME)

    # Handle headers from `http.request.header.<key>` attributes
    for attribute_name in filter(
        lambda attribute_name: attribute_name.startswith(REQUEST_HEADER_ATTRIBUTE_PREFIX),
        attributes.keys(),
    ):
        header_value = attribute_value(segment_span, attribute_name)

        if not header_value:
            continue

        header_name = attribute_name.removeprefix(REQUEST_HEADER_ATTRIBUTE_PREFIX)

        # Handle cases where the SDK hasn't already joined multi-valued headers into a single string
        if isinstance(header_value, list):
            header_value = ", ".join(str(element) for element in header_value)

        header_data[header_name] = header_value

    # Convert header data from a dict to the list of key-value pairs expected by ingest, and header
    # names from lowercase to the more familiar titlecase format
    for lowercase_header_name, header_value in header_data.items():
        titlecase_header_name = "-".join(
            word.capitalize() for word in lowercase_header_name.split("-")
        )
        headers.append([titlecase_header_name, str(header_value)])

    return headers


def _get_event_request(segment_span: CompatibleSpan) -> dict[str, Any]:
    request_data = _extract_attribute_values(segment_span, REQUEST_FIELDS_BY_ATTRIBUTE_NAME)

    # The `_extract_attribute_values` call above may have already set a `url` value, but a full URL
    # is better if we either have it or can reconstruct it. (This is handled outside of
    # `_extract_attribute_values` to allow for the reconstructed fallback.)
    full_url = _get_attribute_value_as_expected_type_if_possible(
        segment_span, ATTRIBUTE_NAMES.URL_FULL
    ) or _reconstruct_url(segment_span)
    if full_url:
        request_data["url"] = full_url

    headers = _get_request_headers(segment_span)
    if headers:
        request_data["headers"] = headers

    if "query_string" in request_data:
        # Convert from a single string to a list of key-value pairs
        request_data["query_string"] = parse_qsl(request_data["query_string"])

    if "data" in request_data:
        try:
            request_data["data"] = json.loads(request_data["data"])
        except Exception:
            pass

        # If the JSON failed to parse, or if it parsed successfully but is the wrong shape (arrays
        # are legal request bodies, though not ones our detectors can handle), drop the data to
        # avoid storing information we can't use.
        if not isinstance(request_data["data"], dict):
            del request_data["data"]

    return request_data


def _get_event_sdk(segment_span: CompatibleSpan) -> dict[str, Any]:
    sdk_data = _extract_attribute_values(segment_span, SDK_FIELDS_BY_ATTRIBUTE_NAME)
    # Only use the SDK data if we have at least a name and version (otherwise any occurrences
    # created by our detectors will fail event schema validation).
    return sdk_data if sdk_data.keys() >= {"name", "version"} else {}


def _get_detector_compatible_spans(spans: list[CompatibleSpan]) -> list[CompatibleSpan]:
    """
    Return a shallow copy of the given span list, with the fields the legacy issue detectors need
    added to each span.

    Spans in the transaction event protocol carried top-level fields whose segment counterparts live
    in `attributes`. Only the legacy detectors (and the occurrence evidence built from what they
    find) still read the old shape, so this runs solely as part of building the fake transaction
    event, rather than on every span the segment consumer handles.
    """
    event_spans: list[CompatibleSpan] = []

    for span in spans:
        attributes = span.get("attributes") or {}
        # A shallow copy is sufficient here, since detectors don't mutate span data
        event_span: CompatibleSpan = {**span}

        description = _get_attribute_value_as_expected_type_if_possible(
            span, ATTRIBUTE_NAMES.SENTRY_DESCRIPTION
        )
        if description:
            event_span["description"] = description
        event_span["timestamp"] = span["end_timestamp"]
        event_span["data"] = {}

        for attribute_name in attributes:
            if attribute_name == ATTRIBUTE_NAMES.SENTRY_DESCRIPTION:
                continue  # already set above, at the top level of the span dict

            value = attribute_value(span, attribute_name)
            if value is not None:
                event_span["data"][attribute_name] = value

        event_spans.append(event_span)

    return event_spans


def build_shim_event_data(
    segment_span: CompatibleSpan, spans: list[CompatibleSpan]
) -> dict[str, Any]:
    """Create a shimmed event payload for performance issue detection."""

    event: dict[str, Any] = {
        "type": "transaction",
        "level": "info",
        "event_id": uuid.uuid4().hex,
        "project_id": segment_span["project_id"],
        "received": segment_span["received"],
        "timestamp": segment_span["end_timestamp"],
        "start_timestamp": segment_span["start_timestamp"],
        "datetime": to_datetime(segment_span["end_timestamp"]).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": "other",
        **_extract_attribute_values(segment_span, TOP_LEVEL_FIELDS_BY_ATTRIBUTE_NAME),
    }

    # Handle cases in which the legacy breadcrumb format is sent
    if "breadcrumbs" in event and isinstance(event["breadcrumbs"], list):
        breadcrumbs = event["breadcrumbs"]
        event["breadcrumbs"] = {"values": breadcrumbs}

    # If the segment is one Relay has converted from a transaction, both its `contexts` and (in the
    # future) `tags` values will have been included as JSON blobs in the segment span's attributes,
    # and will have been added to the event as part of the `_extract_attribute_values` call on
    # `TOP_LEVEL_FIELDS_BY_ATTRIBUTE_NAME` above.
    # TODO: Remove the parentetical from the above comment once we actually are serializing tags.
    event["contexts"] = _get_event_contexts(
        segment_span, existing_context_data=event.get("contexts")
    )
    event["tags"] = _get_event_tags(segment_span, existing_tags_dict=event.get("tags"))
    event["spans"] = _get_detector_compatible_spans(spans)

    user_data = _get_event_user(segment_span)
    if user_data:
        event["user"] = user_data

    sdk_data = _get_event_sdk(segment_span)
    if sdk_data:
        event["sdk"] = sdk_data

    request_data = _get_event_request(segment_span)
    if request_data:
        event["request"] = request_data

    return event
