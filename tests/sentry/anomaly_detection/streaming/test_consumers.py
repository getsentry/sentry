from datetime import datetime
from unittest import mock

import meteorjson as orjson
from arroyo.backends.kafka import KafkaPayload
from arroyo.types import BrokerValue, Message, Partition, Topic
from google.protobuf.timestamp_pb2 import Timestamp
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_pb2 import AnyValue, TraceItem

from sentry.anomaly_detection.streaming.consumers import (
    ERROR_LOG_EVERY_SECONDS,
    FLUSH_INTERVAL_SECONDS,
    GATE_TTL_SECONDS,
    KILLSWITCH_READ_INTERVAL_SECONDS,
    ExtractionStats,
    Killswitch,
    Outcome,
    ProjectGate,
    build_extract_strategy,
    extract_errors,
    extract_spans,
    is_project_enabled,
    signals,
)
from sentry.anomaly_detection.streaming.observation import Kind
from sentry.models.project import Project
from sentry.testutils.helpers.features import Feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.pytest.fixtures import django_db_all

SPAN_TYPE = str(TraceItemType.TRACE_ITEM_TYPE_SPAN).encode()
LOG_TYPE = str(TraceItemType.TRACE_ITEM_TYPE_LOG).encode()


def _event(
    message_type: str = "insert",
    project_id: int = 42,
    tags: list[list[str]] | None = None,
    headers: list[tuple[str, bytes]] | None = None,
) -> KafkaPayload:
    event = {
        "project_id": project_id,
        "event_id": "a" * 32,
        "datetime": "2026-12-18T12:00:00.000000Z",
        "data": {"received": 1797595200.0, "tags": tags or []},
    }
    return KafkaPayload(None, orjson.dumps([2, message_type, event, {}]), headers or [])


def _span(
    attributes: dict[str, AnyValue],
    project_id: int = 42,
    headers: list[tuple[str, bytes]] | None = None,
) -> KafkaPayload:
    raw = TraceItem(
        project_id=project_id,
        item_id=bytes(range(16)),
        item_type=TraceItemType.TRACE_ITEM_TYPE_SPAN,
        timestamp=Timestamp(seconds=1797595200),
        received=Timestamp(seconds=1797595201),
        attributes=attributes,
    ).SerializeToString()
    return KafkaPayload(None, raw, [("item_type", SPAN_TYPE)] if headers is None else headers)


SEGMENT = {
    "sentry.is_segment": AnyValue(bool_value=True),
    "sentry.segment_name": AnyValue(string_value="/checkout"),
    "sentry.environment": AnyValue(string_value="prod"),
}


def test_error_signals() -> None:
    enabled = {42}.__contains__
    _, (with_release,) = extract_errors(_event(tags=[["sentry:release", "1.0"]]), enabled)
    _, (without_release,) = extract_errors(_event(), enabled)

    assert signals(with_release) == ["errors", "errors_by_release"]
    assert signals(without_release) == ["errors"]


def test_spans_without_dim_feed_no_outbound_signal() -> None:
    _, (db,) = extract_spans(
        _span({"sentry.category": AnyValue(string_value="db")}), {42}.__contains__
    )
    assert signals(db) == []


def test_extract_errors_gates_on_header_before_decoding() -> None:
    enabled = mock.Mock(return_value=False)
    payload = KafkaPayload(None, b"not json", [("project_id", b"42")])

    assert extract_errors(payload, enabled) == (Outcome.PROJECT_NOT_ENABLED, ())
    enabled.assert_called_once_with(42)


def test_extract_errors_without_header_gates_after_extraction() -> None:
    outcome, observations = extract_errors(_event(project_id=42), {42}.__contains__)
    assert outcome is Outcome.EXTRACTED
    assert [o.kind for o in observations] == [Kind.ERROR]

    assert extract_errors(_event(project_id=43), {42}.__contains__) == (
        Outcome.PROJECT_NOT_ENABLED,
        (),
    )


def test_extract_errors_skips_replacements() -> None:
    payload = _event("start_delete_groups", headers=[("project_id", b"42")])
    assert extract_errors(payload, {42}.__contains__) == (Outcome.NOT_INSERT, ())


def test_extract_spans_outcomes() -> None:
    enabled = {42}.__contains__

    log = KafkaPayload(None, b"", [("item_type", LOG_TYPE)])
    assert extract_spans(log, enabled) == (Outcome.NOT_SPAN, ())

    disabled = _span(SEGMENT, headers=[("item_type", SPAN_TYPE), ("project_id", b"43")])
    assert extract_spans(disabled, enabled) == (Outcome.PROJECT_NOT_ENABLED, ())

    other = _span({"sentry.op": AnyValue(string_value="ui.render")})
    assert extract_spans(other, enabled) == (Outcome.NO_KIND, ())

    outcome, observations = extract_spans(_span(SEGMENT), enabled)
    assert outcome is Outcome.EXTRACTED
    assert [(o.kind, o.dim) for o in observations] == [(Kind.SEGMENT, "/checkout")]


def test_project_gate_caches_until_expiry() -> None:
    now = 0.0
    is_enabled = mock.Mock(return_value=True)
    gate = ProjectGate(is_enabled, timer=lambda: now)

    assert gate(42) and gate(42)
    assert is_enabled.call_count == 1

    now = GATE_TTL_SECONDS + 1
    is_enabled.return_value = False
    assert not gate(42)
    assert is_enabled.call_count == 2


@django_db_all
def test_is_project_enabled(default_project: Project) -> None:
    assert not is_project_enabled(default_project.id)
    with Feature("projects:anomaly-detection-extraction"):
        assert is_project_enabled(default_project.id)
        assert not is_project_enabled(default_project.id + 1000)


def _incrs(incr: mock.Mock) -> dict[tuple[str, tuple[tuple[str, str], ...]], int]:
    return {
        (c.args[0], tuple(sorted(c.kwargs["tags"].items()))): c.kwargs["amount"]
        for c in incr.call_args_list
    }


@mock.patch("sentry.anomaly_detection.streaming.consumers.metrics.incr")
def test_stats_flush_counts_after_interval(incr: mock.Mock) -> None:
    now = 30.0
    stats = ExtractionStats("spans", clock=lambda: now)
    attributes = {
        **SEGMENT,
        "sentry.op": AnyValue(string_value="http.client"),
        "sentry.domain": AnyValue(string_value="api.example.com"),
        "http.response.status_code": AnyValue(int_value=503),
    }
    _, observations = extract_spans(_span(attributes), {42}.__contains__)

    stats.record(Outcome.EXTRACTED, observations)
    stats.record(Outcome.NO_KIND, ())
    assert incr.call_count == 0

    now += FLUSH_INTERVAL_SECONDS
    stats.record(Outcome.NO_KIND, ())

    assert _incrs(incr) == {
        (
            "anomaly_detection.extractor.messages",
            (("outcome", "extracted"), ("source", "spans")),
        ): 1,
        ("anomaly_detection.extractor.messages", (("outcome", "no_kind"), ("source", "spans"))): 2,
        ("anomaly_detection.extractor.observations", (("kind", "segment"),)): 1,
        ("anomaly_detection.extractor.observations", (("kind", "http_client_span"),)): 1,
        ("anomaly_detection.extractor.observations_by_signal", (("signal", "requests"),)): 1,
        ("anomaly_detection.extractor.observations_by_signal", (("signal", "failed_requests"),)): 1,
        ("anomaly_detection.extractor.observations_by_signal", (("signal", "endpoints"),)): 1,
        ("anomaly_detection.extractor.observations_by_signal", (("signal", "outbound_http"),)): 1,
    }


@mock.patch("sentry.anomaly_detection.streaming.consumers.logger")
def test_strategy_counts_failures_and_rate_limits_their_logs(logger: mock.Mock) -> None:
    commit = mock.Mock()
    stats = mock.Mock(source="errors")
    now = 0.0
    strategy = build_extract_strategy(
        extract_errors, {42}.__contains__, stats, commit, lambda: True, timer=lambda: now
    )
    partition = Partition(Topic("events"), 0)
    produced = datetime(2026, 12, 18, 12)
    broken = KafkaPayload(None, b"{", [])

    strategy.submit(Message(BrokerValue(_event(), partition, 0, produced)))
    strategy.submit(Message(BrokerValue(broken, partition, 1, produced)))
    strategy.submit(Message(BrokerValue(broken, partition, 2, produced)))
    now = ERROR_LOG_EVERY_SECONDS
    strategy.submit(Message(BrokerValue(broken, partition, 3, produced)))
    strategy.poll()
    strategy.join(timeout=1)

    assert [c.args[0] for c in stats.record.call_args_list] == [
        Outcome.EXTRACTED,
        Outcome.FAILED,
        Outcome.FAILED,
        Outcome.FAILED,
    ]
    assert logger.exception.call_count == 2
    commit.assert_any_call({partition: 4})


def test_killswitch_skips_messages_without_extracting() -> None:
    commit = mock.Mock()
    stats = mock.Mock(source="errors")
    extract = mock.Mock()
    strategy = build_extract_strategy(extract, {42}.__contains__, stats, commit, lambda: False)
    partition = Partition(Topic("events"), 0)

    strategy.submit(Message(BrokerValue(_event(), partition, 0, datetime(2026, 12, 18, 12))))
    strategy.poll()
    strategy.join(timeout=1)

    extract.assert_not_called()
    stats.record.assert_called_once_with(Outcome.KILLSWITCH, ())
    commit.assert_any_call({partition: 1})


@django_db_all
def test_killswitch_rereads_the_option_after_its_interval() -> None:
    now = 0.0
    killswitch = Killswitch(timer=lambda: now)
    assert killswitch()

    with override_options({"anomaly_detection.extraction.enabled": False}):
        assert killswitch()
        now = KILLSWITCH_READ_INTERVAL_SECONDS
        assert not killswitch()


def test_extract_spans_reads_the_item_type_header_before_decoding() -> None:
    log = KafkaPayload(None, b"not a trace item", [("item_type", LOG_TYPE)])
    unlabeled = KafkaPayload(None, b"not a trace item", [])

    assert extract_spans(log, {42}.__contains__) == (Outcome.NOT_SPAN, ())
    assert extract_spans(unlabeled, {42}.__contains__) == (Outcome.NOT_SPAN, ())
