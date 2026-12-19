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
from sentry.anomaly_detection.streaming.aggregate import AggregatorState, SeriesMessage
from sentry.anomaly_detection.streaming.consumers import (
    AggregateObservations,
    ReportProgress,
    build_extract_strategy,
    extract_error_payload,
)
from sentry.anomaly_detection.streaming.observation import (
    Kind,
    ObservationBatch,
    Progress,
    Source,
    decode_message,
    encode_message,
)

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
    batch = decode_message(produced.payload.value)
    assert isinstance(batch, ObservationBatch)
    assert batch.source == Source(topic="events", partition=0)
    assert [(o.project_id, o.kind) for o in batch.observations] == [(42, Kind.ERROR)]
    assert storage.consume(Partition(OUTPUT, 0), 1) is None
    commit.assert_any_call({SOURCE: 2})


START = datetime(2024, 1, 8, 12, tzinfo=UTC)


def _drain(storage: MemoryMessageStorage[KafkaPayload], partition: Partition) -> list[KafkaPayload]:
    payloads: list[KafkaPayload] = []
    while (message := storage.consume(partition, len(payloads))) is not None:
        payloads.append(message.payload)
    return payloads


def _message(
    payload: KafkaPayload, partition: Partition, offset: int, seconds: float
) -> Message[KafkaPayload]:
    # Arroyo's Kafka timestamps are UTC without a tzinfo.
    timestamp = (START + timedelta(seconds=seconds)).replace(tzinfo=None)
    return Message(BrokerValue(payload, partition, offset, timestamp))


def test_report_progress_uses_the_clock_only_once_caught_up() -> None:
    storage: MemoryMessageStorage[KafkaPayload] = MemoryMessageStorage()
    broker = LocalBroker(storage, MockedClock())
    broker.create_topic(OUTPUT, partitions=2)
    producer = broker.get_producer()
    unread = Partition(Topic("events"), 1)
    end_offsets = {SOURCE: 2, unread: 5}
    now = START
    strategy = ReportProgress(
        build_extract_strategy(extract_error_payload, producer, OUTPUT, mock.Mock()),
        producer,
        OUTPUT,
        output_partitions=2,
        source_partitions=2,
        # Partition 1 is behind and nothing has been read from it, so it reports nothing.
        starting_offsets={SOURCE: 0, unread: 3},
        end_offset=end_offsets.__getitem__,
        interval=timedelta(seconds=2),
        now=lambda: now,
    )

    now = START + timedelta(seconds=30)
    strategy.submit(_message(_event("insert", 42), SOURCE, 0, seconds=10))
    strategy.poll()  # Behind: one message left.
    strategy.submit(_message(_event("start_delete_groups", 42), SOURCE, 1, seconds=11))
    strategy.poll()  # Caught up, but within the interval.
    now = START + timedelta(seconds=32)
    strategy.poll()

    start_ms = int(START.timestamp() * 1000)
    for index in range(2):
        decoded = [decode_message(p.value) for p in _drain(storage, Partition(OUTPUT, index))]
        progress = [m for m in decoded if isinstance(m, Progress)]
        assert [p.through_ms for p in progress] == [start_ms + 10_000, start_ms + 32_000]
        assert {p.source for p in progress} == {Source(topic="events", partition=0)}
        # Progress comes after the observations it covers.
        assert isinstance(decoded[-1], Progress)


def test_aggregate_strategy_produces_closed_buckets_then_commits_low_water() -> None:
    observations = Partition(OUTPUT, 0)
    buckets = Topic("ad2-series-buckets")
    storage: MemoryMessageStorage[KafkaPayload] = MemoryMessageStorage()
    broker = LocalBroker(storage, MockedClock())
    broker.create_topic(buckets, partitions=1)
    state = AggregatorState(source_topics=["events"])
    state.assign({0: 10})
    commit = mock.Mock()
    strategy = AggregateObservations(
        state, timedelta(seconds=90), commit, OUTPUT, 1, broker.get_producer(), buckets, 1
    )
    source = Source(topic="events", partition=0)
    batch = ObservationBatch(source, list(extract_error_payload(_event("insert", 42))))
    start_ms = int(START.timestamp() * 1000)

    payload = KafkaPayload(b"42", encode_message(batch), [])
    strategy.submit(_message(payload, observations, 10, seconds=5))
    strategy.poll()

    commit.assert_not_called()  # Only progress moves things along.
    assert _drain(storage, Partition(buckets, 0)) == []

    done = Progress(source=source, through_ms=start_ms + 150_000, source_partitions=1)
    payload = KafkaPayload(None, encode_message(done), [])
    strategy.submit(_message(payload, observations, 11, seconds=150))
    strategy.poll()

    bucket, progress = _drain(storage, Partition(buckets, 0))
    assert bucket.key == b"42"
    closed = SeriesMessage.parse_raw(bucket.value).partial
    assert closed is not None
    assert closed.source == Source(topic="ad2-observations", partition=0)
    key = SeriesKey(42, "", Signal.ERRORS, Metric.COUNT)
    assert closed.rows() == [SeriesRow(utc_minute(2024, 1, 8, 12), key, 1.0)]
    assert SeriesMessage.parse_raw(progress.value).progress == Progress(
        source=Source(topic="ad2-observations", partition=0),
        through_ms=start_ms + 60_000,
        source_partitions=1,
    )
    commit.assert_called_with({observations: 12}, force=False)


def test_aggregate_strategy_holds_commits_until_delivery() -> None:
    observations = Partition(OUTPUT, 0)
    producer = mock.Mock()
    delivery: Future[BrokerValue[KafkaPayload]] = Future()
    producer.produce.return_value = delivery
    state = AggregatorState(source_topics=["events"])
    state.assign({0: 0})
    commit = mock.Mock()
    strategy = AggregateObservations(
        state, timedelta(seconds=90), commit, OUTPUT, 1, producer, Topic("ad2-series-buckets"), 1
    )
    through_ms = int(START.timestamp() * 1000) + 150_000
    done = Progress(
        source=Source(topic="events", partition=0), through_ms=through_ms, source_partitions=1
    )

    payload = KafkaPayload(None, encode_message(done), [])
    strategy.submit(_message(payload, observations, 0, seconds=150))
    strategy.poll()
    strategy.poll()

    commit.assert_not_called()

    delivery.set_result(mock.Mock())
    strategy.poll()

    commit.assert_called_once_with({observations: 1}, force=False)


def test_aggregate_strategy_commits_every_partition_sharing_a_delivery() -> None:
    first, second = Partition(OUTPUT, 0), Partition(OUTPUT, 1)
    producer = mock.Mock()
    delivery: Future[BrokerValue[KafkaPayload]] = Future()
    producer.produce.return_value = delivery
    state = AggregatorState(source_topics=["events"])
    state.assign({0: 0, 1: 5})
    commit = mock.Mock()
    strategy = AggregateObservations(
        state, timedelta(seconds=90), commit, OUTPUT, 2, producer, Topic("ad2-series-buckets"), 1
    )
    source = Source(topic="events", partition=0)
    start_ms = int(START.timestamp() * 1000)

    # The second partition's progress closes nothing, so it waits on the first's delivery.
    for partition, offset, source_partitions in ((first, 0, 1), (second, 5, 2)):
        progress = Progress(
            source=source, through_ms=start_ms + 150_000, source_partitions=source_partitions
        )
        payload = KafkaPayload(None, encode_message(progress), [])
        strategy.submit(_message(payload, partition, offset, seconds=150))
    strategy.poll()
    commit.assert_not_called()

    delivery.set_result(mock.Mock())
    strategy.poll()

    commit.assert_called_once_with({first: 1, second: 6}, force=False)
