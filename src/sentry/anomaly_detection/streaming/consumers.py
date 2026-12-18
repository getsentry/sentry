"""Dev consumers for streaming AD2 extraction.

`ad2-extract-errors` and `ad2-extract-spans` read `events` and `snuba-items`,
translate what AD2 measures into observations and produce them to
`ad2-observations`: one message per input message that has any, keyed by project
ID. `ad2-log-observations` reads that topic and logs each observation, and
`ad2-aggregate-observations` aggregates it into series values per time bucket (1/N of
a minute) and produces each closed bucket to `ad2-series-buckets`, one message per
project and bucket. `ad2-log-series-buckets` logs those values.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta

from arroyo.backends.abstract import Producer, ProducerFuture
from arroyo.backends.kafka import KafkaPayload, KafkaProducer
from arroyo.processing.strategies.abstract import ProcessingStrategy, ProcessingStrategyFactory
from arroyo.processing.strategies.commit import CommitOffsets
from arroyo.processing.strategies.produce import Produce
from arroyo.processing.strategies.run_task import RunTask
from arroyo.types import FILTERED_PAYLOAD, BrokerValue, Commit, FilteredPayload, Message, Partition
from arroyo.types import Topic as ArroyoTopic

from sentry.anomaly_detection.streaming.aggregate import (
    SERIES_BUCKETS_TOPIC,
    AggregatorState,
    ProjectBucket,
    bucket_width_ms,
    by_project_bucket,
)
from sentry.anomaly_detection.streaming.extract import extract_error, extract_span, is_span
from sentry.anomaly_detection.streaming.observation import (
    OBSERVATIONS_TOPIC,
    Observation,
    decode_batch,
    encode_batch,
)
from sentry.utils.arroyo_producer import get_arroyo_producer
from sentry.utils.batching_kafka_consumer import create_topics
from sentry.utils.kafka_config import get_topic_definition

logger = logging.getLogger(__name__)


def _ensure_topic(name: str) -> str:
    """The real name of a dev-only topic, created if it doesn't exist.

    These topics aren't in sentry-kafka-schemas, so devserver doesn't create them.
    """
    definition = get_topic_definition(name)
    create_topics(definition["cluster"], [definition["real_topic_name"]])
    return definition["real_topic_name"]


def _to_payload(
    message: Message[KafkaPayload], extract: Callable[[KafkaPayload], Sequence[Observation]]
) -> KafkaPayload | FilteredPayload:
    try:
        observations = extract(message.payload)
    except Exception:
        logger.exception("ad2.extract.failed")
        return FILTERED_PAYLOAD
    if not observations:
        return FILTERED_PAYLOAD
    # One input message describes one event, so its observations share a project.
    key = str(observations[0].project_id).encode("ascii")
    return KafkaPayload(key, encode_batch(observations), [])


def build_extract_strategy(
    extract: Callable[[KafkaPayload], Sequence[Observation]],
    producer: Producer[KafkaPayload],
    topic: ArroyoTopic,
    commit: Commit,
) -> ProcessingStrategy[KafkaPayload]:
    return RunTask(
        function=lambda message: _to_payload(message, extract),
        next_step=Produce(producer, topic, CommitOffsets(commit)),
    )


def extract_error_payload(payload: KafkaPayload) -> Sequence[Observation]:
    observation = extract_error(payload.value)
    return [observation] if observation is not None else []


def extract_span_payload(payload: KafkaPayload) -> Sequence[Observation]:
    if not is_span(payload.headers):
        return []
    return extract_span(payload.value)


class _ExtractStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    def __init__(self, extract: Callable[[KafkaPayload], Sequence[Observation]]) -> None:
        self.extract = extract
        self.topic = ArroyoTopic(_ensure_topic(OBSERVATIONS_TOPIC))
        self.producer: KafkaProducer = get_arroyo_producer(
            f"sentry.anomaly_detection.streaming.{type(self).__name__}", OBSERVATIONS_TOPIC
        )

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        return build_extract_strategy(self.extract, self.producer, self.topic, commit)

    def shutdown(self) -> None:
        self.producer.close()


class ExtractErrorsStrategyFactory(_ExtractStrategyFactory):
    def __init__(self) -> None:
        super().__init__(extract_error_payload)


class ExtractSpansStrategyFactory(_ExtractStrategyFactory):
    def __init__(self) -> None:
        super().__init__(extract_span_payload)


def _log_observations(message: Message[KafkaPayload]) -> None:
    for observation in decode_batch(message.payload.value):
        logger.info("ad2.observation", extra=observation.to_dict())


class LogObservationsStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    def __init__(self) -> None:
        _ensure_topic(OBSERVATIONS_TOPIC)

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        return RunTask(function=_log_observations, next_step=CommitOffsets(commit))


class AggregateObservations(ProcessingStrategy[KafkaPayload]):
    """Apply observations to `state` and produce each bucket as it closes.

    Each poll closes what it can, produces it, and queues the partitions' low-water
    offsets behind those deliveries. Offsets are committed only once everything produced
    before them is acknowledged, so a crash replays a closed bucket rather than losing it.
    """

    def __init__(
        self,
        state: AggregatorState,
        lateness: timedelta,
        commit: Commit,
        input_topic: ArroyoTopic,
        producer: Producer[KafkaPayload],
        output_topic: ArroyoTopic,
    ) -> None:
        self.state = state
        self.lateness = lateness
        self.commit = commit
        self.input_topic = input_topic
        self.producer = producer
        self.output_topic = output_topic
        self.pending: deque[
            tuple[list[ProducerFuture[BrokerValue[KafkaPayload]]], dict[Partition, int]]
        ] = deque()

    def submit(self, message: Message[KafkaPayload | FilteredPayload]) -> None:
        value = message.value
        assert isinstance(value, BrokerValue)
        observations: list[Observation] = []
        if not isinstance(message.payload, FilteredPayload):
            try:
                observations = decode_batch(message.payload.value)
            except Exception:
                logger.exception("ad2.aggregate.decode_failed")
        timestamp_ms = int(value.timestamp.timestamp() * 1000)
        self.state.partitions[value.partition.index].apply(value.offset, timestamp_ms, observations)

    def poll(self) -> None:
        self._close()
        self._commit_delivered(force=False)

    def _close(self) -> None:
        futures: list[ProducerFuture[BrokerValue[KafkaPayload]]] = []
        offsets: dict[Partition, int] = {}
        for index, partition_state in self.state.partitions.items():
            dropped_before = (partition_state.late, partition_state.early)
            rows = partition_state.close(self.lateness)
            for project_bucket in by_project_bucket(rows, partition_state.width_ms):
                payload = KafkaPayload(
                    str(project_bucket.project_id).encode("ascii"),
                    project_bucket.json().encode(),
                    [],
                )
                futures.append(self.producer.produce(self.output_topic, payload))
            late = partition_state.late - dropped_before[0]
            early = partition_state.early - dropped_before[1]
            if late or early:
                logger.info(
                    "ad2.aggregate.dropped",
                    extra={"partition": index, "late": late, "early": early},
                )
            offsets[Partition(self.input_topic, index)] = partition_state.low_water()
        if not offsets:
            return
        if not futures and self.pending:
            # Nothing new closed, so these offsets wait on the same deliveries as the last.
            self.pending[-1] = (self.pending[-1][0], offsets)
        else:
            self.pending.append((futures, offsets))

    def _commit_delivered(self, force: bool) -> None:
        delivered: dict[Partition, int] | None = None
        while self.pending and all(future.done() for future in self.pending[0][0]):
            futures, offsets = self.pending.popleft()
            for future in futures:
                future.result()  # Raise if a delivery failed, rather than commit past it.
            delivered = offsets
        if delivered is not None:
            self.commit(delivered, force=force)

    def join(self, timeout: float | None = None) -> None:
        self._close()
        deadline = None if timeout is None else time.monotonic() + timeout
        while any(not f.done() for futures, _ in self.pending for f in futures):
            if deadline is not None and time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        self._commit_delivered(force=True)

    def close(self) -> None:
        pass

    def terminate(self) -> None:
        pass


class AggregateObservationsStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    def __init__(self, lateness_seconds: int, buckets_per_minute: int) -> None:
        self.input_topic = ArroyoTopic(_ensure_topic(OBSERVATIONS_TOPIC))
        self.output_topic = ArroyoTopic(_ensure_topic(SERIES_BUCKETS_TOPIC))
        self.producer: KafkaProducer = get_arroyo_producer(
            "sentry.anomaly_detection.streaming.aggregate", SERIES_BUCKETS_TOPIC
        )
        self.lateness = timedelta(seconds=lateness_seconds)
        # Outlives the strategy, which arroyo recreates on every assignment change.
        self.state = AggregatorState(width_ms=bucket_width_ms(buckets_per_minute))

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        self.state.assign({partition.index: offset for partition, offset in partitions.items()})
        return AggregateObservations(
            self.state, self.lateness, commit, self.input_topic, self.producer, self.output_topic
        )

    def shutdown(self) -> None:
        self.producer.close()


def _log_project_bucket(message: Message[KafkaPayload]) -> None:
    project_bucket = ProjectBucket.parse_raw(message.payload.value)
    for row in project_bucket.rows():
        logger.info(
            "ad2.series_bucket",
            extra={
                "start": row.ts.isoformat(),
                "width_ms": project_bucket.width_ms,
                "series": str(row.key),
                "value": row.value,
            },
        )


class LogSeriesBucketsStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    def __init__(self) -> None:
        _ensure_topic(SERIES_BUCKETS_TOPIC)

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        return RunTask(function=_log_project_bucket, next_step=CommitOffsets(commit))
