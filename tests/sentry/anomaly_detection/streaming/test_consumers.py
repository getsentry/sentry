from datetime import datetime
from unittest import mock

import meteorjson as orjson
from arroyo.backends.kafka import KafkaPayload
from arroyo.backends.local.backend import LocalBroker
from arroyo.backends.local.storages.memory import MemoryMessageStorage
from arroyo.types import BrokerValue, Message, Partition, Topic
from arroyo.utils.clock import MockedClock

from sentry.anomaly_detection.streaming.consumers import (
    build_extract_strategy,
    extract_error_payload,
)
from sentry.anomaly_detection.streaming.observation import Kind, decode_batch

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
