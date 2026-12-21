import meteorjson as orjson
from google.protobuf.timestamp_pb2 import Timestamp
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_pb2 import AnyValue, TraceItem

from sentry.anomaly_detection.streaming.extract import (
    extract_error,
    extract_span,
    is_span,
    user_hash,
)
from sentry.anomaly_detection.streaming.observation import (
    Kind,
    Observation,
    ObservationBatch,
    Progress,
    Source,
    decode_message,
    encode_message,
)


def _insert(tags: list[list[str]], state: dict[str, bool] | None = None) -> bytes:
    event = {
        "project_id": 42,
        "event_id": "a" * 32,
        "group_id": 7,
        "datetime": "2026-12-18T12:00:01.500000Z",
        "data": {"received": 1797595202.25, "title": "boom", "tags": tags},
    }
    return orjson.dumps([2, "insert", event, state or {"is_new": True, "is_regression": False}])


def _span(
    attributes: dict[str, AnyValue],
    client_sample_rate: float = 0.0,
    server_sample_rate: float = 0.0,
) -> bytes:
    return TraceItem(
        project_id=42,
        item_id=bytes(range(16)),
        item_type=TraceItemType.TRACE_ITEM_TYPE_SPAN,
        timestamp=Timestamp(seconds=1797595201, nanos=500_000_000),
        received=Timestamp(seconds=1797595202),
        attributes=attributes,
        client_sample_rate=client_sample_rate,
        server_sample_rate=server_sample_rate,
    ).SerializeToString()


def test_error_insert() -> None:
    raw = _insert([["environment", "prod"], ["sentry:release", "1.0"], ["sentry:user", "id:1"]])

    assert extract_error(raw) == Observation(
        project_id=42,
        env="prod",
        timestamp_ms=1797595201500,
        received_ms=1797595202250,
        id="a" * 32,
        kind=Kind.ERROR,
        dim="",
        weight=1.0,
        release="1.0",
        user_hash=user_hash("id:1"),
        group_id=7,
        title="boom",
        is_new=True,
        is_regression=False,
    )


def test_error_without_environment_release_or_user() -> None:
    observation = extract_error(_insert([]))

    assert observation is not None
    assert (observation.env, observation.release, observation.user_hash) == ("", None, None)


def test_error_skips_replacements() -> None:
    assert extract_error(orjson.dumps([2, "start_delete_groups", {"project_id": 42}])) is None


def test_span_matching_several_kinds() -> None:
    raw = _span(
        {
            "sentry.is_segment": AnyValue(bool_value=True),
            "sentry.segment_name": AnyValue(string_value="/checkout"),
            "sentry.op": AnyValue(string_value="http.client"),
            "sentry.domain": AnyValue(string_value="api.example.com"),
            "sentry.environment": AnyValue(string_value="prod"),
            "sentry.duration_ms": AnyValue(double_value=12.5),
            "sentry.status": AnyValue(string_value="internal_error"),
            "http.response.status_code": AnyValue(string_value="503"),
        },
        client_sample_rate=0.5,
        server_sample_rate=0.25,
    )

    observations = extract_span(raw)

    assert [(o.kind, o.dim) for o in observations] == [
        (Kind.SEGMENT, "/checkout"),
        (Kind.HTTP_CLIENT_SPAN, "api.example.com"),
    ]
    segment, http = observations
    assert (segment.env, segment.weight, segment.duration_ms) == ("prod", 8.0, 12.5)
    assert (segment.timestamp_ms, segment.received_ms) == (1797595201500, 1797595202000)
    assert segment.id == bytes(range(16)).hex()
    assert (segment.http_status, http.http_status) == (503, None)
    assert segment.failed_status is http.failed_status is True


def test_db_span_with_unset_sample_rates_and_ok_status() -> None:
    raw = _span(
        {
            "sentry.category": AnyValue(string_value="db"),
            "db.name": AnyValue(string_value="orders"),
            "sentry.status": AnyValue(string_value="ok"),
        }
    )

    (observation,) = extract_span(raw)

    assert (observation.kind, observation.dim, observation.env) == (Kind.DB_SPAN, "orders", "")
    assert observation.weight == 1.0
    assert observation.failed_status is False


def test_span_matching_no_kind_is_dropped() -> None:
    assert extract_span(_span({"sentry.op": AnyValue(string_value="ui.render")})) == []


def test_is_span_reads_the_item_type_header() -> None:
    span_type = str(TraceItemType.TRACE_ITEM_TYPE_SPAN).encode()
    log_type = str(TraceItemType.TRACE_ITEM_TYPE_LOG).encode()

    assert is_span([("project_id", b"42"), ("item_type", span_type)])
    assert not is_span([("item_type", log_type)])
    assert not is_span([])


def test_messages_round_trip() -> None:
    error = extract_error(_insert([["environment", "prod"]]))
    spans = extract_span(
        _span(
            {
                "sentry.is_segment": AnyValue(bool_value=True),
                "sentry.op": AnyValue(string_value="http.client"),
            }
        )
    )

    assert error is not None
    source = Source(topic="snuba-items", partition=3)
    for observations in ([error], spans):
        batch = ObservationBatch(source, observations)
        assert decode_message(encode_message(batch)) == batch
    progress = Progress(source=source, through_ms=1, source_partitions=8)
    assert decode_message(encode_message(progress)) == progress
