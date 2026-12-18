from concurrent.futures import Future
from datetime import UTC, datetime, timedelta
from unittest import mock

import meteorjson as orjson
from arroyo.backends.kafka import KafkaPayload
from arroyo.backends.local.backend import LocalBroker
from arroyo.backends.local.storages.memory import MemoryMessageStorage
from arroyo.types import BrokerValue, Message, Partition, Topic
from arroyo.utils.clock import MockedClock

from sentry.anomaly_detection.contracts import Metric, SeriesKey, SeriesRow, Signal, utc_minute
from sentry.anomaly_detection.streaming.aggregate import AggregatorState, ProjectBucket
from sentry.anomaly_detection.streaming.consumers import (
    AggregateObservations,
    build_extract_strategy,
    extract_error_payload,
)
from sentry.anomaly_detection.streaming.extract import extract_error
from sentry.anomaly_detection.streaming.observation import Kind, decode_batch, encode_batch

SOURCE = Partition(Topic("events"), 0)
OUTPUT = Topic("ad2-observations")


def _event(message_type: str, project_id: int) -> KafkaPayload:
    event = {
        "project_id": project_id,
        "event_id": "a" * 32,
        "datetime": "2024-01-08T12:00:00.000000Z",
        "data": {"received": 1704715200.0, "tags": []},
    }
    return KafkaPayload(None, orjson.dumps([2, message_type, event, {}]), [])


def test_extract_strategy_produces_keyed_observations_and_commits() -> None:
    storage: MemoryMessageStorage[KafkaPayload] = MemoryMessageStorage()
    broker = LocalBroker(storage, MockedClock())
    broker.create_topic(OUTPUT, partitions=1)
    commit = mock.Mock()
    strategy = build_extract_strategy(extract_error_payload, broker.get_producer(), OUTPUT, commit)

    now = datetime(2024, 1, 8, 12)
    strategy.submit(Message(BrokerValue(_event("insert", 42), SOURCE, 0, now)))
    strategy.submit(Message(BrokerValue(_event("start_delete_groups", 42), SOURCE, 1, now)))
    strategy.poll()
    strategy.join(timeout=1)

    produced = storage.consume(Partition(OUTPUT, 0), 0)
    assert produced is not None
    assert produced.payload.key == b"42"
    (observation,) = decode_batch(produced.payload.value)
    assert (observation.project_id, observation.kind) == (42, Kind.ERROR)
    assert storage.consume(Partition(OUTPUT, 0), 1) is None
    commit.assert_any_call({SOURCE: 2})


def test_aggregate_strategy_produces_closed_buckets_then_commits_low_water() -> None:
    observations = Partition(OUTPUT, 0)
    buckets = Topic("ad2-series-buckets")
    storage: MemoryMessageStorage[KafkaPayload] = MemoryMessageStorage()
    broker = LocalBroker(storage, MockedClock())
    broker.create_topic(buckets, partitions=1)
    state = AggregatorState()
    state.assign({0: 10})
    commit = mock.Mock()
    strategy = AggregateObservations(
        state, timedelta(seconds=90), commit, OUTPUT, broker.get_producer(), buckets
    )
    error = extract_error(_event("insert", 42).value)
    assert error is not None
    start = datetime(2024, 1, 8, 12, tzinfo=UTC)

    batch = KafkaPayload(b"42", encode_batch([error]), [])
    strategy.submit(Message(BrokerValue(batch, observations, 10, start + timedelta(seconds=5))))
    strategy.poll()

    commit.assert_called_with({observations: 10}, force=False)
    assert storage.consume(Partition(buckets, 0), 0) is None

    empty = KafkaPayload(b"42", encode_batch([]), [])
    strategy.submit(Message(BrokerValue(empty, observations, 11, start + timedelta(seconds=150))))
    strategy.poll()

    produced = storage.consume(Partition(buckets, 0), 0)
    assert produced is not None
    assert produced.payload.key == b"42"
    key = SeriesKey(42, "", Signal.ERRORS, Metric.COUNT)
    assert ProjectBucket.parse_raw(produced.payload.value).rows() == [
        SeriesRow(utc_minute(2024, 1, 8, 12), key, 1.0)
    ]
    commit.assert_called_with({observations: 12}, force=False)


def test_aggregate_strategy_holds_commits_until_delivery() -> None:
    observations = Partition(OUTPUT, 0)
    producer = mock.Mock()
    delivery: Future[BrokerValue[KafkaPayload]] = Future()
    producer.produce.return_value = delivery
    state = AggregatorState()
    state.assign({0: 0})
    commit = mock.Mock()
    strategy = AggregateObservations(
        state, timedelta(seconds=90), commit, OUTPUT, producer, Topic("ad2-series-buckets")
    )
    error = extract_error(_event("insert", 42).value)
    assert error is not None
    start = datetime(2024, 1, 8, 12, tzinfo=UTC)

    batch = KafkaPayload(b"42", encode_batch([error]), [])
    strategy.submit(Message(BrokerValue(batch, observations, 0, start + timedelta(seconds=150))))
    strategy.poll()
    strategy.poll()

    commit.assert_not_called()

    delivery.set_result(mock.Mock())
    strategy.poll()

    commit.assert_called_once_with({observations: 1}, force=False)
