import meteorjson as orjson
import msgspec
import pytest

from sentry.spans.consumers.process.factory import (
    OUTAGE_DETECTOR_SPAN_DECODER,
    StatusCodeAttributeValue,
    decode_process_span_event,
)


def _valid_span(**overrides: object) -> dict[str, object]:
    span: dict[str, object] = {
        "organization_id": 1,
        "project_id": 12,
        "trace_id": "b" * 32,
        "span_id": "a" * 16,
        "parent_span_id": "c" * 16,
        "start_timestamp": 1699999999.0,
        "end_timestamp": 1700000000.0,
        "received": 1700000001.0,
        "retention_days": 90,
        "name": "test-span",
        "status": "ok",
        "is_segment": False,
        "attributes": {
            "sentry.segment.id": {"type": "string", "value": "a" * 16},
            "some.other.attr": {"type": "integer", "value": 42},
        },
    }
    span.update(overrides)
    return span


def test_decode_returns_struct_fields() -> None:
    event = decode_process_span_event(orjson.dumps(_valid_span()))

    assert event.organization_id == 1
    assert event.project_id == 12
    assert event.trace_id == "b" * 32
    assert event.span_id == "a" * 16
    assert event.parent_span_id == "c" * 16
    assert event.start_timestamp == 1699999999.0
    assert event.end_timestamp == 1700000000.0
    assert event.received == 1700000001.0
    assert event.retention_days == 90
    assert event.name == "test-span"
    assert event.status == "ok"
    assert event.is_segment is False


def test_decode_ignores_unknown_fields() -> None:
    # Unknown top-level keys and unmodeled attributes are skipped, not an error.
    payload = _valid_span(event_id="d" * 32, links=[{"trace_id": "e" * 32}], extra="ignored")
    event = decode_process_span_event(orjson.dumps(payload))
    assert event.trace_id == "b" * 32


def test_decode_extracts_segment_id() -> None:
    event = decode_process_span_event(orjson.dumps(_valid_span()))
    assert event.segment_id == "a" * 16


@pytest.mark.parametrize("segment_id", ["aa:bb", "aa:bb:cc", "not-a-span-id", "aa:bb:cc:dd:ee:f"])
def test_decode_rejects_invalid_segment_id(segment_id: str) -> None:
    payload = _valid_span(attributes={"sentry.segment.id": {"type": "string", "value": segment_id}})

    with pytest.raises(msgspec.ValidationError):
        decode_process_span_event(orjson.dumps(payload))


def test_decode_without_segment_id_attribute() -> None:
    event = decode_process_span_event(
        orjson.dumps(_valid_span(attributes={"some.other.attr": {"type": "integer", "value": 1}}))
    )
    assert event.segment_id is None


def test_decode_without_attributes() -> None:
    payload = _valid_span()
    del payload["attributes"]
    event = decode_process_span_event(orjson.dumps(payload))

    assert event.attributes is None
    assert event.segment_id is None


@pytest.mark.parametrize("parent_span_id", ["c" * 16, None])
@pytest.mark.parametrize("is_segment", [True, False, None])
def test_is_segment_span(parent_span_id: str | None, is_segment: bool | None) -> None:
    event = decode_process_span_event(
        orjson.dumps(_valid_span(parent_span_id=parent_span_id, is_segment=is_segment))
    )
    assert event.is_segment_span == (parent_span_id is None or bool(is_segment))


@pytest.mark.parametrize(
    "missing_field",
    [
        "organization_id",
        "project_id",
        "trace_id",
        "span_id",
        "start_timestamp",
        "end_timestamp",
        "received",
        "retention_days",
        "status",
    ],
)
def test_decode_raises_on_missing_required_field(missing_field: str) -> None:
    payload = _valid_span()
    del payload[missing_field]

    with pytest.raises(msgspec.ValidationError):
        decode_process_span_event(orjson.dumps(payload))


def test_decode_tolerates_missing_name() -> None:
    # `name` is nullable in the schema and Relay may omit the key. A missing
    # `name` decodes to None rather than raising.
    payload = _valid_span()
    del payload["name"]

    event = decode_process_span_event(orjson.dumps(payload))
    assert event.name is None


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("trace_id", 123),
        ("span_id", None),
        ("start_timestamp", "not-a-number"),
        ("status", None),
    ],
)
def test_decode_raises_on_wrong_type(field: str, bad_value: object) -> None:
    with pytest.raises(msgspec.ValidationError):
        decode_process_span_event(orjson.dumps(_valid_span(**{field: bad_value})))


def test_decode_coerces_integer_timestamps() -> None:
    # JSON numbers without a fractional part decode into the float fields.
    event = decode_process_span_event(
        orjson.dumps(_valid_span(start_timestamp=1699999999, end_timestamp=1700000000))
    )
    assert event.start_timestamp == 1699999999.0
    assert event.end_timestamp == 1700000000.0


def test_optional_fields_default_when_absent() -> None:
    payload = _valid_span()
    del payload["parent_span_id"]
    del payload["is_segment"]

    event = decode_process_span_event(orjson.dumps(payload))
    assert event.parent_span_id is None
    assert event.is_segment is None


def test_decode_extracts_outage_detector_attributes() -> None:
    payload = _valid_span(
        attributes={
            "sentry.op": {"type": "string", "value": "http.client"},
            "url.full": {"type": "string", "value": "https://api.example.com/v1/charges"},
            "http.url": {"type": "string", "value": "https://api.example.com/v1/http-url"},
            "url": {"type": "string", "value": "https://api.example.com/v1/url"},
            "sentry.description": {"type": "string", "value": "GET https://api.example.com/v1"},
            "http.response.status_code": {"type": "integer", "value": 503},
            "sentry.status_code": {"type": "string", "value": "502"},
            "sentry.status": {"type": "string", "value": "cancelled"},
            "sentry.client_sample_rate": {"type": "double", "value": 0.25},
            "sentry.server_sample_rate": {"type": "integer", "value": 1},
            "sentry.platform": {"type": "string", "value": "python"},
            "sentry.sdk.name": {"type": "string", "value": "sentry.python.django"},
            "sentry.origin": {"type": "string", "value": "auto.http.httpx"},
        }
    )
    attributes = OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(payload)).attributes
    assert attributes is not None
    assert attributes.op is not None and attributes.op.value == "http.client"
    assert attributes.url_full is not None
    assert attributes.url_full.value == "https://api.example.com/v1/charges"
    assert attributes.http_url is not None
    assert attributes.http_url.value == "https://api.example.com/v1/http-url"
    assert attributes.url is not None and attributes.url.value == "https://api.example.com/v1/url"
    assert attributes.description is not None
    assert attributes.description.value == "GET https://api.example.com/v1"
    assert attributes.http_status_code is not None and attributes.http_status_code.as_int == 503
    assert attributes.sentry_status_code is not None
    assert attributes.sentry_status_code.as_int == 502
    assert attributes.sentry_status is not None
    assert attributes.sentry_status.as_str == "cancelled"
    assert attributes.client_sample_rate is not None
    assert attributes.client_sample_rate.value == 0.25
    assert attributes.server_sample_rate is not None
    server_sample_rate = attributes.server_sample_rate.value
    assert isinstance(server_sample_rate, float) and server_sample_rate == 1.0
    assert attributes.platform is not None and attributes.platform.value == "python"
    assert attributes.sdk_name is not None
    assert attributes.sdk_name.value == "sentry.python.django"
    assert attributes.origin is not None and attributes.origin.value == "auto.http.httpx"


def test_decode_without_outage_detector_attributes() -> None:
    event = OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(_valid_span()))
    assert event.segment_id == "a" * 16
    attributes = event.attributes
    assert attributes is not None
    assert attributes.op is None
    assert attributes.url_full is None
    assert attributes.http_url is None
    assert attributes.url is None
    assert attributes.description is None
    assert attributes.http_status_code is None
    assert attributes.sentry_status_code is None
    assert attributes.sentry_status is None
    assert attributes.client_sample_rate is None
    assert attributes.server_sample_rate is None
    assert attributes.platform is None
    assert attributes.sdk_name is None
    assert attributes.origin is None


@pytest.mark.parametrize(
    "value,expected",
    [
        (200, 200),
        ("200", 200),
        ("²", None),
        ("-1", None),
        ("9" * 5000, None),
        (None, None),
        (True, None),
        (False, None),
        (200.0, 200),
        (200.5, None),
    ],
)
def test_status_code_as_int(value: object, expected: int | None) -> None:
    payload = _valid_span(attributes={"http.response.status_code": {"value": value}})
    attributes = OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(payload)).attributes
    assert attributes is not None and attributes.http_status_code is not None
    assert attributes.http_status_code.as_int == expected


@pytest.mark.parametrize("name", ["http.url", "url", "sentry.description"])
@pytest.mark.parametrize(
    "value,expected",
    [
        ("https://api.example.com/", "https://api.example.com/"),
        ("", None),
        (None, None),
        (1, None),
        (1.5, None),
        (True, None),
        (["https://api.example.com/"], None),
        ({"value": "https://api.example.com/"}, None),
    ],
)
def test_decode_accepts_any_url_attribute_type(
    name: str, value: object, expected: str | None
) -> None:
    payload = _valid_span(attributes={name: {"value": value}})
    attributes = OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(payload)).attributes
    assert attributes is not None
    attribute = {
        "http.url": attributes.http_url,
        "url": attributes.url,
        "sentry.description": attributes.description,
    }[name]
    assert attribute is not None and attribute.as_str == expected


@pytest.mark.parametrize(
    "name,value",
    [
        ("url.full", 1),
        ("sentry.op", ["http.client"]),
        ("http.response.status_code", [503]),
        ("sentry.client_sample_rate", "0.5"),
    ],
)
def test_decode_rejects_wrong_attribute_type(name: str, value: object) -> None:
    payload = _valid_span(attributes={name: {"value": value}})
    with pytest.raises(msgspec.ValidationError):
        OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(payload))
    decode_process_span_event(orjson.dumps(payload))


@pytest.mark.parametrize(
    "value,scrubbed",
    [
        ("[Filtered]", True),
        ("[max-breadth]", True),
        ("503", False),
        ("Filtered", False),
        (503, False),
        (None, False),
    ],
)
def test_status_code_is_scrubbed(value: int | str | None, scrubbed: bool) -> None:
    assert StatusCodeAttributeValue(value=value).is_scrubbed is scrubbed
