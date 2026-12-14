import dataclasses
from typing import Any, cast
from unittest import mock

import pytest
from sentry_conventions.attributes import ATTRIBUTE_METADATA, ATTRIBUTE_NAMES, AttributeType
from sentry_kafka_schemas.schema_types.ingest_spans_v1 import SpanEvent

from sentry.spans.consumers.process_segments.shim import (
    REQUEST_FIELDS_BY_ATTRIBUTE_NAME,
    SENTRY_EVENT_SERIALIZED_TAGS,
    build_shim_event_data,
    make_compatible,
)
from sentry.spans.consumers.process_segments.types import (
    Attributes,
    CompatibleSpan,
    attribute_value,
)
from tests.sentry.spans.consumers.process import build_mock_span
from tests.sentry.spans.consumers.process_segments.test_convert import SPAN_KAFKA_MESSAGE


def build_segment_span(**kwargs: Any) -> CompatibleSpan:
    segment_span = build_mock_span(project_id=415, is_segment=True, hash="dogs_are_great", **kwargs)
    return make_compatible(segment_span)


def test_attribute_value_default() -> None:
    assert attribute_value({}, "custom", default="fallback") == "fallback"
    assert (
        attribute_value({"attributes": {"custom": {"value": None}}}, "custom", default="fallback")
        is None
    )


@pytest.mark.parametrize(
    "value",
    [
        {"pathname": "/api/items", "search": "?page=1"},
        [1, "mixed", False],
        [1, ["nested", "array"]],
        [{"role": "user", "content": "Help me"}],
    ],
)
def test_attribute_value_preserves_structured_values(value: Any) -> None:
    span = {"attributes": {"custom": {"value": value}}}

    assert attribute_value(span, "custom") == value
    assert attribute_value(span, "custom", default="fallback") == value


def test_attribute_value_default_for_missing_envelope_or_value() -> None:
    assert attribute_value({"attributes": {"custom": None}}, "custom", default="fallback") == (
        "fallback"
    )
    assert attribute_value({"attributes": {"custom": {}}}, "custom", default="fallback") == (
        "fallback"
    )


def test_attribute_value_preserves_structured_deprecated_attribute() -> None:
    url = {"pathname": "/api/items", "search": "?page=1"}
    span = {"attributes": {"url": {"value": url}}}

    assert attribute_value(span, "url.full") == url


def test_make_compatible_deprecated_op() -> None:
    span = build_mock_span(project_id=1)
    span["attributes"] = {"span.op": {"type": "string", "value": "http.client"}}
    assert make_compatible(span)["op"] == "http.client"


def test_make_compatible() -> None:
    message = {**SPAN_KAFKA_MESSAGE}
    attributes: Attributes = {
        "sentry.exclusive_time_ms": {"type": "double", "value": 100.0},
        **message["attributes"],  # type:ignore[dict-item]
    }
    message["attributes"] = attributes
    compatible = make_compatible(cast(SpanEvent, message))
    assert compatible["exclusive_time"] == 100.0
    assert compatible["op"] == message["attributes"]["sentry.op"]["value"]  # type: ignore[index]

    # Pre-existing tags got overwritten:
    assert compatible["sentry_tags"] == {
        "description": "normalized_description",
        "environment": "development",
        "platform": "python",
        "release": "backend@24.7.0.dev0+c45b49caed1e5fcbf70097ab3f434b487c359b6b",
        "sdk.name": "sentry.python.django",
    }


class TestBuildShimEventData:
    def test_preserves_structured_detector_data(self) -> None:
        url = {"pathname": "/api/items", "search": "?page=1"}
        bindings = ["item", 42, ["nested"]]
        segment_span = build_segment_span()
        child_span = make_compatible(
            build_mock_span(
                project_id=415,
                parent_span_id=segment_span["span_id"],
                attributes={
                    "url": {"type": "object", "value": url},
                    "db.sql.bindings": {"type": "array", "value": bindings},
                },
            )
        )

        event = build_shim_event_data(segment_span, [segment_span, child_span])

        assert event["spans"][1]["data"]["url"] == url
        assert event["spans"][1]["data"]["db.sql.bindings"] == bindings

    def test_sets_top_level_event_fields(self) -> None:
        segment_span = build_segment_span(
            attributes={
                "sentry.segment.name": {"value": "/dogpark", "type": "string"},
                "sentry.dist": {"value": "1.0", "type": "string"},
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert event["type"] == "transaction"
        assert event["level"] == "info"
        assert event["dist"] == attribute_value(segment_span, "sentry.dist")
        assert event["environment"] == attribute_value(segment_span, "sentry.environment")
        assert event["platform"] == attribute_value(segment_span, "sentry.platform")
        assert event["project_id"] == segment_span["project_id"]
        assert event["received"] == segment_span["received"]
        assert event["release"] == attribute_value(segment_span, "sentry.release")
        assert event["start_timestamp"] == segment_span["start_timestamp"]
        assert event["timestamp"] == segment_span["end_timestamp"]
        assert event["transaction"] == attribute_value(segment_span, "sentry.segment.name")

    def test_value_normalization(self) -> None:
        with (
            # Add to the list of fields we pull in order to demonstrate cases we don't currently hit
            mock.patch.dict(
                REQUEST_FIELDS_BY_ATTRIBUTE_NAME,
                {
                    ATTRIBUTE_NAMES.HTTP_REQUEST_BODY_SIZE: "body_size",
                    ATTRIBUTE_NAMES.HTTP_REQUEST_CONNECT_START: "connect_start",
                    ATTRIBUTE_NAMES.HTTP_REQUEST_DURATION: "duration",
                    ATTRIBUTE_NAMES.HTTP_REQUEST_RESEND_COUNT: "resend_count",
                    ATTRIBUTE_NAMES.HTTP_REQUEST_RESPONSE_END: "response_end",
                    ATTRIBUTE_NAMES.HTTP_REQUEST_RESPONSE_START: "response_start",
                    ATTRIBUTE_NAMES.HTTP_REQUEST_SAME_ORIGIN: "same_origin",
                    ATTRIBUTE_NAMES.HTTP_REQUEST_WORKER_START: "worker_start",
                    ATTRIBUTE_NAMES.HTTP_RESPONSE_BODY_DECODED_SIZE: "decoded_size",
                    ATTRIBUTE_NAMES.SENTRY_HTTP_PREFETCH: "prefetch",
                    "http.client_ip": "client_ip",
                    "dogs_are_great": "dogs_are_great",
                },
            ),
            # Switch one of the fields we pull to be `any`-typed to show that behavior, since no
            # attributes registered in `sentry_conventions` currently use that type designation
            mock.patch.dict(
                ATTRIBUTE_METADATA,
                {
                    "http.request.connect_start": dataclasses.replace(
                        ATTRIBUTE_METADATA["http.request.connect_start"], type=AttributeType.ANY
                    )
                },
            ),
        ):
            segment_span = build_segment_span(
                attributes={
                    # Attributes sent as their expected type - used as is
                    "http.request.duration": {"value": 415, "type": "integer"},
                    "http.request.response_start": {"value": 908.13, "type": "double"},
                    "os.rooted": {"value": False, "type": "boolean"},
                    "sentry.sdk.name": {"value": "sentry.python", "type": "string"},
                    "sentry.sdk.version": {"value": "11.21", "type": "string"},
                    "sentry.sdk.integrations": {"value": ["fetch_integration"], "type": "array"},
                    # Attribute with expected type `any`` - used as is
                    "http.request.connect_start": {"value": "4:15", "type": "string"},
                    # Unrecognized attribute - used as is
                    "dogs_are_great": {"value": True, "type": "boolean"},
                    # Attributes with wrong but fixable types - converted
                    "sentry.release": {"value": 12.31, "type": "double"},
                    "user.id": {"value": 1231908, "type": "integer"},
                    "http.client_ip": {"value": False, "type": "boolean"},
                    "http.request.response_end": {"value": 2012, "type": "integer"},
                    # Attributes with wrong and unfixable types - dropped (first two should be
                    # bools, next three should be ints, last should be a double)
                    "http.request.same_origin": {"value": "false", "type": "string"},
                    "sentry.http.prefetch": {"value": 0, "type": "integer"},
                    "http.request.body.size": {"value": 20.13, "type": "double"},
                    "http.response.body.decoded_size": {"value": "1121415", "type": "string"},
                    "http.request.resend_count": {"value": False, "type": "boolean"},
                    "http.request.worker_start": {"value": "809.514", "type": "string"},
                }
            )
            event = build_shim_event_data(segment_span, [segment_span])

            # Types as expected - values used as is
            assert event["contexts"]["os"] == {"rooted": False, "type": "os"}
            assert event["sdk"] == {
                "name": "sentry.python",
                "version": "11.21",
                "integrations": ["fetch_integration"],
            }
            # Fixable types - values stringified
            assert event["release"] == "12.31"
            assert segment_span["sentry_tags"]["release"] == "12.31"
            assert event["user"] == {"id": "1231908"}
            # Everything we patched in: `duration` and `response_start` (already expected type),
            # `connect_start` (typed as `any`), and `dogs_are_great` (unrecognized) all used as is,
            # `client_ip` stringified, `response_end` floatified, all others dropped as unfixable.
            # The type check on `response_end` is to assure the conversion actually happened, since
            # 2012 and 2012.0 would pass the same equality checks.
            assert event["request"] == {
                "duration": 415,
                "response_start": 908.13,
                "dogs_are_great": True,
                "connect_start": "4:15",
                "client_ip": "False",
                "response_end": 2012.0,
            }
            assert isinstance(event["request"]["response_end"], float)

    def test_handles_falsy_values_appropriately(self) -> None:
        # Add to the list of fields we pull in order to demonstrate cases we don't currently hit
        with mock.patch.dict(
            REQUEST_FIELDS_BY_ATTRIBUTE_NAME,
            {
                ATTRIBUTE_NAMES.HTTP_REQUEST_RESEND_COUNT: "resend_count",
                ATTRIBUTE_NAMES.HTTP_REQUEST_RESPONSE_START: "response_start",
                ATTRIBUTE_NAMES.HTTP_REQUEST_RESPONSE_END: "response_end",
                ATTRIBUTE_NAMES.HTTP_REQUEST_SAME_ORIGIN: "same_origin",
            },
        ):
            segment_span = build_segment_span(
                attributes={
                    # Correctly a boolean, int, and double, respectively - will be kept
                    "os.rooted": {"value": False, "type": "boolean"},
                    "http.request.resend_count": {"value": 0, "type": "integer"},
                    "http.request.response_start": {"value": 0.0, "type": "double"},
                    # Will be stringified and floatified, respectively
                    "sentry.release": {"value": False, "type": "boolean"},
                    "http.request.response_end": {"value": 0, "type": "integer"},
                    # Bool expected - will be dropped
                    "http.request.same_origin": {"value": 0, "type": "integer"},
                    # Empty - will be dropped
                    "http.request.method": {"value": "", "type": "string"},
                    "sentry.sdk.integrations": {"value": [], "type": "array"},
                    # Not part of the test - only here so the SDK data isn't dropped
                    "sentry.sdk.name": {"value": "sentry.python", "type": "string"},
                    "sentry.sdk.version": {"value": "11.21", "type": "string"},
                }
            )
            event = build_shim_event_data(segment_span, [segment_span])

            # `rooted` kept as a bool
            assert event["contexts"]["os"] == {"rooted": False, "type": "os"}
            # `release` stringified
            assert event["release"] == "False"
            assert segment_span["sentry_tags"]["release"] == "False"
            # `resend_count` and `response_start` kept as is, `response_end` floatified, `method`
            # dropped because it's empty, `same_origin` dropped because it's the wrong type. The
            # type checks are to ensure the conversions happened, since 0, 0.0, and False all would
            # pass the same equality checks.
            assert event["request"] == {
                "resend_count": 0,
                "response_start": 0.0,
                "response_end": 0.0,
            }
            assert type(event["request"]["resend_count"]) is int
            assert type(event["request"]["response_start"]) is float
            assert type(event["request"]["response_end"]) is float
            # `integrations` dropped because it's empty
            assert event["sdk"] == {"name": "sentry.python", "version": "11.21"}

    def test_defaults_platform_to_other(self) -> None:
        segment_span_empty_platform = build_segment_span(
            attributes={"sentry.platform": {"value": "", "type": "string"}}
        )
        segment_span_no_platform = build_segment_span()
        no_platform_attributes = segment_span_no_platform["attributes"]
        assert no_platform_attributes is not None
        del no_platform_attributes["sentry.platform"]

        event_empty_platform = build_shim_event_data(
            segment_span_empty_platform, [segment_span_empty_platform]
        )
        event_no_platform = build_shim_event_data(
            segment_span_no_platform, [segment_span_no_platform]
        )

        assert event_empty_platform["platform"] == "other"
        assert event_no_platform["platform"] == "other"

    def test_reconstructs_contexts(self) -> None:
        segment_span = build_segment_span(
            attributes={
                "browser.name": {"value": "Chrome", "type": "string"},
                "browser.version": {"value": "120", "type": "string"},
                "device.family": {"value": "Mac", "type": "string"},
                "os.name": {"value": "Mac OS X", "type": "string"},
                "os.version": {"value": "14.5", "type": "string"},
                "process.runtime.name": {"value": "CPython", "type": "string"},
                "process.runtime.version": {"value": "3.13.1", "type": "string"},
                "sentry.profile_id": {"value": "11211231415908", "type": "string"},
                "sentry.transaction.op": {"value": "fetch", "type": "string"},
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])
        contexts = event["contexts"]

        assert contexts["browser"] == {
            "name": "Chrome",
            "version": "120",
            "type": "browser",
        }
        assert contexts["device"] == {
            "family": "Mac",
            "type": "device",
        }
        assert contexts["os"] == {
            "name": "Mac OS X",
            "version": "14.5",
            "type": "os",
        }
        assert contexts["profile"] == {
            "profile_id": "11211231415908",
            "type": "profile",
        }
        assert contexts["runtime"] == {
            "name": "CPython",
            "version": "3.13.1",
            "type": "runtime",
        }
        assert contexts["trace"] == {
            "trace_id": segment_span["trace_id"],
            "span_id": segment_span["span_id"],
            "op": "fetch",
            "hash": "dogs_are_great",
            "type": "trace",
        }

    def test_reconstructs_tags(self) -> None:
        segment_span = build_segment_span(
            attributes={
                "dog.name": {"value": "charlie", "type": "string"},
                "dog.type": {"value": "goofy", "type": "string"},
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert sorted(event["tags"]) == [["dog.name", "charlie"], ["dog.type", "goofy"]]

    def test_excludes_attributes_used_elsewhere_in_the_event_from_tags(self) -> None:
        segment_span = build_segment_span(
            attributes={
                # This is the only attribute which should be kept as a tag, as the rest are used in
                # other places in the event
                "dog.name": {"value": "maisey", "type": "string"},
                # These end up at the top level of the event
                "sentry.segment.name": {"value": "/dogpark", "type": "string"},
                "sentry.platform": {"value": "python", "type": "string"},
                # These end up in `event["contexts"]`
                "sentry.profile_id": {"value": "11211231415908", "type": "string"},
                "browser.name": {"value": "chrome", "type": "string"},
                "resource.os.name": {"value": "OSX", "type": "string"},
                # These end up in `event["user"]`
                "user.id": {"value": "1231908", "type": "string"},
                "user.geo.city": {"value": "Boston", "type": "string"},
                # These end up in `event["sdk"]`
                "sentry.sdk.name": {"value": "sentry.python", "type": "string"},
                "sentry.sdk.version": {"value": "4.15.13", "type": "string"},
                # These end up in various parts of `event["request"]`
                "url.domain": {"value": "dogs.are.great", "type": "string"},
                "url.query": {"value": "dogs=great", "type": "string"},
                "http.request.body.data": {
                    "value": '{"so": "much", "fur": "everywhere"}',
                    "type": "string",
                },
                "http.request.header.content-type": {"value": "application/json", "type": "string"},
                "user_agent.original": {"value": "Mozilla/5.0 (Dogs)", "type": "string"},
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert event["tags"] == [["dog.name", "maisey"]]

    def test_excludes_non_string_attributes_from_tags(self) -> None:
        segment_span = build_segment_span(
            attributes={
                "dog.name": {"value": "charlie", "type": "string"},
                "dog.weight": {"value": 58.4, "type": "double"},
                "dogs.age": {"value": 13, "type": "integer"},
                "is_good": {"value": True, "type": "boolean"},
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert event["tags"] == [["dog.name", "charlie"]]

    def test_reconstructs_user(self) -> None:
        segment_span = build_segment_span(
            attributes={
                "user.id": {"value": "1231908", "type": "string"},
                "user.email": {"value": "maisey@dogpark.com", "type": "string"},
                "user.name": {"value": "maiseythedog", "type": "string"},
                "user.ip_address": {"value": "192.168.0.1", "type": "string"},
                "user.geo.country_code": {"value": "US", "type": "string"},
                "user.geo.region": {"value": "United States", "type": "string"},
                "user.geo.subdivision": {"value": "Massachusetts", "type": "string"},
                "user.geo.city": {"value": "Boston", "type": "string"},
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert event["user"] == {
            "id": "1231908",
            "email": "maisey@dogpark.com",
            "username": "maiseythedog",  # Not `user.name` - `event["user"]["username"]` is correct
            "ip_address": "192.168.0.1",
            "geo": {
                "country_code": "US",
                "region": "United States",
                "subdivision": "Massachusetts",
                "city": "Boston",
            },
        }

    def test_ensures_string_user_id(self) -> None:
        segment_span = build_segment_span(
            attributes={"user.id": {"value": 1231908, "type": "integer"}}
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert event["user"] == {"id": "1231908"}

    def test_reconstructs_user_with_only_geo(self) -> None:
        # Relay derives `user.geo.*` from the client IP on both paths, but only ever gets identity
        # from the SDK, so geo-only is the normal shape for a segment from the span buffer.
        segment_span = build_segment_span(
            attributes={"user.geo.city": {"value": "Boston", "type": "string"}}
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert event["user"] == {"geo": {"city": "Boston"}}

    def test_reconstructs_sdk(self) -> None:
        segment_span = build_segment_span(
            attributes={
                "sentry.sdk.name": {"value": "sentry.python", "type": "string"},
                "sentry.sdk.version": {"value": "4.15.13", "type": "string"},
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert event["sdk"] == {"name": "sentry.python", "version": "4.15.13"}

    def test_sdk_fields_only_kept_if_name_and_version_present(self) -> None:
        # The `sdk` dict must have both `name` and `version` or the event data on the occurrence
        # will fail schema validation, so we only include it if we have both
        no_version_segment_span = build_segment_span(
            attributes={"sentry.sdk.name": {"value": "sentry.python", "type": "string"}}
        )
        no_version_event = build_shim_event_data(no_version_segment_span, [no_version_segment_span])
        assert "sdk" not in no_version_event

        no_name_segment_span = build_segment_span(
            attributes={"sentry.sdk.version": {"value": "4.15.13", "type": "string"}}
        )
        no_name_event = build_shim_event_data(no_name_segment_span, [no_name_segment_span])
        assert "sdk" not in no_name_event

        only_integrations_segment_span = build_segment_span(
            attributes={
                "sentry.sdk.integrations": {"value": ["fetch_integration"], "type": "array"}
            }
        )
        only_integrations_event = build_shim_event_data(
            only_integrations_segment_span, [only_integrations_segment_span]
        )
        assert "sdk" not in only_integrations_event

        with_both_segment_span = build_segment_span(
            attributes={
                "sentry.sdk.name": {"value": "sentry.python", "type": "string"},
                "sentry.sdk.version": {"value": "4.15.13", "type": "string"},
                "sentry.sdk.integrations": {"value": ["fetch_integration"], "type": "array"},
            }
        )
        with_both_event = build_shim_event_data(with_both_segment_span, [with_both_segment_span])
        assert with_both_event["sdk"] == {
            "name": "sentry.python",
            "version": "4.15.13",
            "integrations": ["fetch_integration"],
        }

    def test_reconstructs_request(self) -> None:
        segment_span = build_segment_span(
            attributes={
                "url.full": {"value": "https://dogs.are.great/dogpark", "type": "string"},
                "http.request.method": {"value": "GET", "type": "string"},
                "url.query": {"value": "sort=squirrels_caught&order=desc", "type": "string"},
                "http.request.body.data": {"value": '{"name": "Maisey"}', "type": "string"},
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert event["request"] == {
            "url": "https://dogs.are.great/dogpark",
            "method": "GET",
            "query_string": [("sort", "squirrels_caught"), ("order", "desc")],  # Params are parsed
            "data": {"name": "Maisey"},
        }

    @pytest.mark.parametrize(
        "url_attribute_names",
        (
            # Low -> high priority; we should use the highest priority one we have
            ("url.template", "http.route", "url.path", "url.full"),
            ("url.template", "http.route", "url.path"),
            ("url.template", "http.route"),
            ("url.template",),
        ),
        ids=repr,
    )
    def test_url_attribute_prioritization(self, url_attribute_names: tuple[str, ...]) -> None:
        # Which URL attribute we get is SDK-dependent, and the injection detectors match against
        # concrete URLs, so the most specific one present should win.
        segment_span = build_segment_span(
            attributes={
                attribute_name: {"value": f"{attribute_name}_value", "type": "string"}
                # Sort the names alphabetically so they're not added in priority order, thus proving
                # that it really is our prioritization that's controlling which one we use.
                for attribute_name in sorted(url_attribute_names)
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        # In each test case, the attribute names are ordered in increasing order of priority, so the
        # last one should always win
        assert event["request"]["url"] == f"{url_attribute_names[-1]}_value"

    def test_empty_attributes_do_not_displace_non_empty_ones(self) -> None:
        # Higher-priority attributes are listed last so that they overwrite lower-priority ones,
        # but that shouldn't mean that bad values can overwrite good ones.
        segment_span = build_segment_span(
            attributes={
                "url.path": {"value": "/dogpark", "type": "string"},  # lower priority, good value
                "url.full": {"value": "", "type": "string"},  # higher priority, but bad value
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert event["request"]["url"] == "/dogpark"

    @pytest.mark.parametrize(
        ("additional_server_attributes", "expected_url"),
        (
            (  # HTTP with default port
                {
                    "url.scheme": {"value": "http", "type": "string"},
                    "server.port": {"value": 80, "type": "integer"},
                },
                "http://dogs.are.great/dogpark",
            ),
            (  # HTTP with non-default port
                {
                    "url.scheme": {"value": "http", "type": "string"},
                    "server.port": {"value": 8080, "type": "integer"},
                },
                "http://dogs.are.great:8080/dogpark",
            ),
            (  # HTTPS with default port
                {
                    "url.scheme": {"value": "https", "type": "string"},
                    "server.port": {"value": 443, "type": "integer"},
                },
                "https://dogs.are.great/dogpark",
            ),
            (  # HTTPS with non-default port
                {
                    "url.scheme": {"value": "https", "type": "string"},
                    "server.port": {"value": 8443, "type": "integer"},
                },
                "https://dogs.are.great:8443/dogpark",
            ),
            (  # IPV6 without brackets
                {
                    "server.address": {"value": "::1", "type": "string"},
                },
                "http://[::1]/dogpark",
            ),
            (  # IPV6 with brackets
                {
                    "server.address": {"value": "[::1]", "type": "string"},
                },
                "http://[::1]/dogpark",
            ),
            (  # IPV6 with port
                {
                    "server.address": {"value": "::1", "type": "string"},
                    "server.port": {"value": 8080, "type": "integer"},
                },
                "http://[::1]:8080/dogpark",
            ),
            (  # No scheme or port
                {},
                "http://dogs.are.great/dogpark",
            ),
            (  # No host
                {
                    "server.address": {"value": "", "type": "string"},
                },
                "/dogpark",
            ),
        ),
        ids=repr,
    )
    def test_reconstructs_full_url(
        self, additional_server_attributes: Attributes, expected_url: str
    ) -> None:
        # OTel spans
        segment_span = build_segment_span(
            attributes={
                "url.path": {"value": "/dogpark", "type": "string"},
                "server.address": {"value": "dogs.are.great", "type": "string"},
                **additional_server_attributes,
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert event["request"]["url"] == expected_url

    def test_reconstructs_request_headers(self) -> None:
        segment_span = build_segment_span(
            attributes={
                # Header with dedicated attribute name
                "user_agent.original": {"value": "Mozilla/5.0 (Dogs)", "type": "string"},
                # Same header, keyed using the catch-all header attribute convention (should get
                # dropped as a duplicate)
                "http.request.header.user-agent": {
                    "value": ["Mozilla/5.0 (Dogs)"],
                    "type": "array",
                },
                # Single-element array value (should get pulled out of the array)
                "http.request.header.referer": {
                    "value": ["https://dogs.are.great/"],
                    "type": "array",
                },
                # Multiple-element array value (should get joined into a single string)
                "http.request.header.accept-encoding": {
                    "value": ["gzip", "br"],
                    "type": "array",
                },
                # String value (should be used as is)
                "http.request.header.content-type": {
                    "value": "application/json",
                    "type": "string",
                },
                # Empty value (should be ignored)
                "http.request.header.x-empty": {
                    "value": [],
                    "type": "array",
                },
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        assert event["request"]["headers"] == [
            ["User-Agent", "Mozilla/5.0 (Dogs)"],
            ["Referer", "https://dogs.are.great/"],
            ["Accept-Encoding", "gzip, br"],
            ["Content-Type", "application/json"],
        ]

    @pytest.mark.parametrize(
        "body",
        (
            "dogs are great!",  # Not valid JSON
            '"dogs are great!"',  # Valid JSON because of the inner quotes, but not a dict
            '[{"dog": "Maisey"}]',  # Valid JSON but not a dict
            "90813",  # Valid JSON but not a dict
            "null",  # Valid JSON but not a dict
        ),
        ids=repr,
    )
    def test_drops_invalid_request_bodies(self, body: str) -> None:
        # Our detectors can only use dict-shaped request bodies, so if we have either invalid JSON
        # or valid JSON of the wrong shape, we can't use it. (Because such values aren't always
        # globally invalid (just useless to us), we don't error out, just skip them.)
        segment_span = build_segment_span(
            attributes={
                "url.path": {"value": "/dogpark", "type": "string"},
                "sentry.transaction.method": {"value": "GET", "type": "string"},
                "http.request.body.data": {"value": body, "type": "string"},
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])

        # Invalid request body was dropped, but the rest of the request data made it through
        assert event["request"] == {"url": "/dogpark", "method": "GET"}

    def test_reinflates_serialized_values(self) -> None:
        segment_span = build_segment_span(
            attributes={
                ATTRIBUTE_NAMES.SENTRY_EVENT_SERIALIZED_EXTRA: {
                    "value": '{"num_dogs": 2, "co_best_dogs": ["maisey", "charlie"]}',
                    "type": "string",
                },
                ATTRIBUTE_NAMES.SENTRY_EVENT_SERIALIZED_BREADCRUMBS: {
                    "value": '{"values": [{"type": "default", "message": "dogs are great!"}]}',
                    "type": "string",
                },
                ATTRIBUTE_NAMES.SENTRY_EVENT_SERIALIZED_CONTEXTS: {
                    "value": (
                        "{"
                        + '"browser": {"name": "Chrome", "version": "120", "type": "browser"}, '
                        + '"response": {"status_code": 200, "type": "response"}'
                        + "}"
                    ),
                    "type": "string",
                },
                SENTRY_EVENT_SERIALIZED_TAGS: {  # Not yet in sentry-conventions
                    "value": '{"dog.name": "charlie", "dog.type": "goofy"}',
                    "type": "string",
                },
            }
        )

        event = build_shim_event_data(segment_span, [segment_span])
        contexts = event["contexts"]

        assert event["extra"] == {"num_dogs": 2, "co_best_dogs": ["maisey", "charlie"]}
        assert event["breadcrumbs"] == {
            "values": [{"type": "default", "message": "dogs are great!"}]
        }
        assert contexts["browser"] == {"name": "Chrome", "version": "120", "type": "browser"}
        assert contexts["response"] == {"status_code": 200, "type": "response"}
        # Context types the serialized value doesn't include are still rederived from attributes
        assert contexts["profile"] == {
            "profile_id": "dbae2b82559649a1a34a2878134a007b",
            "type": "profile",
        }
        assert contexts["trace"]["trace_id"] == segment_span["trace_id"]

    def test_handles_malformed_serialized_values(self) -> None:
        # Unlike a request body, which legitimately isn't always JSON, these are written by Relay
        # and should always parse - so failing to is worth reporting rather than skipping quietly.
        segment_span = build_segment_span(
            attributes={
                # Not valid JSON
                "sentry.event.serialized_extra": {"value": "adopt don't shop", "type": "string"},
                # This should parse just fine
                "sentry.event.serialized_breadcrumbs": {
                    "value": '{"values": [{"type": "default", "message": "dogs are great!"}]}',
                    "type": "string",
                },
            }
        )

        with mock.patch(
            "sentry.spans.consumers.process_segments.shim.logger.exception"
        ) as mock_logger_exception:
            event = build_shim_event_data(segment_span, [segment_span])

            # The unparseable `extra` value was skipped, but the `breadcrumbs` value still came
            # through
            assert "extra" not in event
            assert event["breadcrumbs"] == {
                "values": [{"type": "default", "message": "dogs are great!"}]
            }
            mock_logger_exception.assert_called_with(
                "Failed to parse serialized 'extra' attribute for shim transaction event",
                extra={"span_id": segment_span["span_id"]},
            )

    def test_adds_top_level_fields_to_spans(self) -> None:
        # In the transaction event protocol these lived at the top level of each span rather than
        # in `attributes`, and the legacy detectors (plus the occurrence evidence built from what
        # they find) still read them there.
        segment_span = build_segment_span(
            span_op="http.server",
            description="GET /dogpark",
            attributes={"sentry.exclusive_time_ms": {"value": 100.0, "type": "double"}},
        )
        raw_chld_span_description = (
            'SELECT "dog"."name", "dog"."age" FROM "dog" WHERE "dog"."id" = 1121'
        )
        normalized_chld_span_description = (
            'SELECT "dog"."name", "dog"."age" FROM "dog" WHERE "dog"."id" = %s'
        )
        child_span = make_compatible(
            build_mock_span(
                project_id=415,
                span_op="db",
                description=raw_chld_span_description,
                hash="adopt_dont_shop",
                attributes={
                    "sentry.normalized_description": {
                        "value": normalized_chld_span_description,
                        "type": "string",
                    },
                    "sentry.exclusive_time_ms": {"value": 7.0, "type": "double"},
                },
            )
        )

        event = build_shim_event_data(segment_span, [segment_span, child_span])
        # We make copies of the spans when we put them into the shim event, so these are different
        # from `segment_span` and `child_span` (tested separately, but that's why we have to pull
        # them out of the event rather than using the ones we just created).
        event_segment_span, event_child_span = event["spans"]

        assert event_segment_span["op"] == "http.server"
        assert event_segment_span["description"] == "GET /dogpark"
        assert event_segment_span["hash"] == "dogs_are_great"
        assert event_segment_span["exclusive_time"] == 100.0
        assert event_segment_span["timestamp"] == segment_span["end_timestamp"]

        assert event_child_span["op"] == "db"
        # Even when there's a normalized description, it's the raw one which goes at the top level
        assert event_child_span["description"] == raw_chld_span_description
        assert event_child_span["hash"] == "adopt_dont_shop"
        assert event_child_span["exclusive_time"] == 7.0
        assert event_child_span["timestamp"] == child_span["end_timestamp"]

    def test_adds_sentry_tags_to_spans(self) -> None:
        shared_attributes = {
            "sentry.environment": {"value": "production", "type": "string"},
            "sentry.release": {"value": "9.0.8", "type": "string"},
            "sentry.platform": {"value": "python", "type": "string"},
            "sentry.sdk.name": {"value": "sentry.python.flask", "type": "string"},
        }
        normalized_description = 'SELECT "dog"."name", "dog"."age" FROM "dog" WHERE "dog"."id" = %s'
        segment_span = build_segment_span(
            span_op="http.server",
            description="GET /dogpark",
            attributes=shared_attributes,
        )
        child_span = make_compatible(
            build_mock_span(
                project_id=415,
                span_op="db",
                description='SELECT "dog"."name", "dog"."age" FROM "dog" WHERE "dog"."id" = 1121',
                attributes={
                    **shared_attributes,
                    "sentry.system": {"value": "postgresql", "type": "string"},
                    "sentry.normalized_description": {
                        "value": normalized_description,
                        "type": "string",
                    },
                },
            )
        )

        event = build_shim_event_data(segment_span, [segment_span, child_span])
        event_segment_span, event_child_span = event["spans"]

        # Relay only sets a normalized description when it knows how to scrub the span's raw
        # description, so spans without one (like the segment span) don't get a `description` value
        # here. (Detectors which look for one will fall back to the top-level description in that
        # case.)
        assert event_segment_span["sentry_tags"] == {
            "environment": "production",
            "platform": "python",
            "release": "9.0.8",
            "sdk.name": "sentry.python.flask",
        }
        assert event_child_span["sentry_tags"] == {
            "description": normalized_description,
            "environment": "production",
            "platform": "python",
            "release": "9.0.8",
            "sdk.name": "sentry.python.flask",
            "system": "postgresql",
        }

    def test_copies_attributes_into_span_data(self) -> None:
        segment_span = build_segment_span()
        assert segment_span["attributes"]  # mypy appeasement

        event = build_shim_event_data(segment_span, [segment_span])
        [event_span] = event["spans"]

        for key in segment_span["attributes"]:
            assert event_span["data"][key] == attribute_value(segment_span, key)

    def test_does_not_modify_the_spans_it_is_given(self) -> None:
        segment_span = build_segment_span(description="SELECT * FROM dogs")

        event = build_shim_event_data(segment_span, [segment_span])
        [event_span] = event["spans"]

        assert event_span is not segment_span
        for legacy_field in ("description", "timestamp", "data"):
            assert legacy_field in event_span
            assert legacy_field not in segment_span
