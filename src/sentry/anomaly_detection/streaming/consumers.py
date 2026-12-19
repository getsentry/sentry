"""Dev consumers for streaming AD2 extraction.

`ad2-extract-errors` and `ad2-extract-spans` read `events` and `snuba-items`,
translate what AD2 measures into observations and produce them to
`ad2-observations`: one message per input message that has any, keyed by project
ID. `ad2-log-observations` reads that topic and logs each observation, and
`ad2-aggregate-observations` aggregates it into totals per time bucket (1/N of a
minute) and produces each closed bucket to `ad2-series-buckets`, one message per
project and bucket. `ad2-log-series-buckets` logs their values.

`ad2-detect-episodes` merges those into the last few hours of each series, checks each
minute for anomalies as it completes, and produces changes to episodes to
`ad2-episodes`, keyed by organization ID (a fake one for now). `ad2-log-episodes` logs
those.

Each stage also sends `Progress` for its input partitions to every partition of its
output topic. The aggregator closes buckets against the slowest extraction source,
detection completes minutes against the slowest aggregator partition, and a stage that
reads episodes can do the same with detection's.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from arroyo.backends.abstract import Producer, ProducerFuture
from arroyo.backends.kafka import KafkaPayload, KafkaProducer
from arroyo.processing.strategies.abstract import ProcessingStrategy, ProcessingStrategyFactory
from arroyo.processing.strategies.commit import CommitOffsets
from arroyo.processing.strategies.produce import Produce
from arroyo.processing.strategies.run_task import RunTask
from arroyo.types import FILTERED_PAYLOAD, BrokerValue, Commit, FilteredPayload, Message, Partition
from arroyo.types import Topic as ArroyoTopic
from confluent_kafka import Consumer as ConfluentConsumer
from confluent_kafka import TopicPartition
from confluent_kafka.admin import AdminClient

from sentry.anomaly_detection.evaluation.rate_shifts import RateShiftTrackerConfig
from sentry.anomaly_detection.streaming.aggregate import (
    MINUTE_MS,
    SERIES_BUCKETS_TOPIC,
    AggregatorState,
    SeriesMessage,
    bucket_width_ms,
    closed_progress,
    project_partials,
)
from sentry.anomaly_detection.streaming.detect import DetectorState, rate_shift_window_minutes
from sentry.anomaly_detection.streaming.episodes import EPISODES_TOPIC, EpisodeMessage
from sentry.anomaly_detection.streaming.extract import extract_error, extract_span, is_span
from sentry.anomaly_detection.streaming.history import HistoryState
from sentry.anomaly_detection.streaming.observation import (
    OBSERVATIONS_TOPIC,
    Observation,
    ObservationBatch,
    Progress,
    Source,
    decode_message,
    encode_message,
)
from sentry.conf.types.kafka_definition import Topic
from sentry.utils.arroyo_producer import get_arroyo_producer
from sentry.utils.batching_kafka_consumer import create_topics
from sentry.utils.kafka_config import (
    get_kafka_admin_cluster_options,
    get_kafka_consumer_cluster_options,
    get_topic_definition,
)

logger = logging.getLogger(__name__)


def _ensure_topic(name: str) -> str:
    """The real name of a dev-only topic, created if it doesn't exist.

    These topics aren't in sentry-kafka-schemas, so devserver doesn't create them.
    """
    definition = get_topic_definition(name)
    create_topics(definition["cluster"], [definition["real_topic_name"]])
    return definition["real_topic_name"]


def _partition_count(topic: Topic | str) -> int:
    definition = get_topic_definition(topic)
    name = definition["real_topic_name"]
    admin = AdminClient(get_kafka_admin_cluster_options(definition["cluster"]))
    return len(admin.list_topics(topic=name, timeout=10).topics[name].partitions)


def _timestamp_ms(value: BrokerValue[KafkaPayload]) -> int:
    timestamp = value.timestamp
    if timestamp.tzinfo is None:
        # Arroyo's Kafka timestamps are UTC without a tzinfo.
        timestamp = timestamp.replace(tzinfo=UTC)
    return int(timestamp.timestamp() * 1000)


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
    value = message.value
    assert isinstance(value, BrokerValue)
    source = Source(topic=value.partition.topic.name, partition=value.partition.index)
    # One input message describes one event, so its observations share a project.
    key = str(observations[0].project_id).encode("ascii")
    return KafkaPayload(key, encode_message(ObservationBatch(source, list(observations))), [])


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


@dataclass
class _InputPosition:
    next_offset: int
    # Kafka time of the last message consumed; None until there is one.
    consumed_ms: int | None = None
    # The last progress sent, which later progress never goes below.
    reported_ms: int = 0


class ReportProgress(ProcessingStrategy[KafkaPayload]):
    """Run `inner`, and every `interval` send how far each input partition has been consumed.

    While a partition is behind, that's the Kafka time of its last message. Once everything
    in it has been consumed it's the current time, so an idle partition still advances.
    Nothing is reported for a partition that's behind and hasn't been read from yet.

    `inner` has to produce with the same producer by the time its `submit` returns, which
    is what keeps progress behind the data it covers.
    """

    def __init__(
        self,
        inner: ProcessingStrategy[KafkaPayload],
        producer: Producer[KafkaPayload],
        output_topic: ArroyoTopic,
        output_partitions: int,
        source_partitions: int,
        starting_offsets: Mapping[Partition, int],
        end_offset: Callable[[Partition], int],
        interval: timedelta,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.inner = inner
        self.producer = producer
        self.output_topic = output_topic
        self.output_partitions = output_partitions
        self.source_partitions = source_partitions
        self.positions = {
            partition: _InputPosition(offset) for partition, offset in starting_offsets.items()
        }
        self.end_offset = end_offset
        self.interval = interval
        self.now = now
        self.next_report = now()

    def submit(self, message: Message[KafkaPayload]) -> None:
        value = message.value
        assert isinstance(value, BrokerValue)
        # Raises MessageRejected under backpressure, before the position moves.
        self.inner.submit(message)
        position = self.positions[value.partition]
        position.next_offset = value.next_offset
        position.consumed_ms = _timestamp_ms(value)

    def poll(self) -> None:
        self.inner.poll()
        if self.now() >= self.next_report:
            self._report()
            self.next_report = self.now() + self.interval

    def _report(self) -> None:
        for partition, position in self.positions.items():
            # Read the clock before the end offset, so messages that land after the check
            # are about as new as `now_ms` or newer. The lateness allowance covers the rest.
            now_ms = int(self.now().timestamp() * 1000)
            caught_up = position.next_offset >= self.end_offset(partition)
            through_ms = now_ms if caught_up else position.consumed_ms
            if through_ms is None:
                continue
            position.reported_ms = max(position.reported_ms, through_ms)
            progress = Progress(
                source=Source(topic=partition.topic.name, partition=partition.index),
                through_ms=position.reported_ms,
                source_partitions=self.source_partitions,
            )
            payload = KafkaPayload(None, encode_message(progress), [])
            for index in range(self.output_partitions):
                self.producer.produce(Partition(self.output_topic, index), payload)

    def join(self, timeout: float | None = None) -> None:
        self.inner.join(timeout)

    def close(self) -> None:
        self.inner.close()

    def terminate(self) -> None:
        self.inner.terminate()


class _ExtractStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    def __init__(
        self,
        input_topic: Topic,
        extract: Callable[[KafkaPayload], Sequence[Observation]],
        progress_interval_seconds: float,
    ) -> None:
        self.extract = extract
        self.progress_interval = timedelta(seconds=progress_interval_seconds)
        self.topic = ArroyoTopic(_ensure_topic(OBSERVATIONS_TOPIC))
        self.output_partitions = _partition_count(OBSERVATIONS_TOPIC)
        self.source_partitions = _partition_count(input_topic)
        self.producer: KafkaProducer = get_arroyo_producer(
            f"sentry.anomaly_detection.streaming.{type(self).__name__}", OBSERVATIONS_TOPIC
        )
        # Only asked for end offsets. It never subscribes, so its group is never used.
        cluster = get_topic_definition(input_topic)["cluster"]
        self.offsets_client = ConfluentConsumer(
            {**get_kafka_consumer_cluster_options(cluster), "group.id": "ad2-extract-end-offsets"}
        )

    def _end_offset(self, partition: Partition) -> int:
        _, high = self.offsets_client.get_watermark_offsets(
            TopicPartition(partition.topic.name, partition.index), timeout=5
        )
        return high

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        return ReportProgress(
            build_extract_strategy(self.extract, self.producer, self.topic, commit),
            self.producer,
            self.topic,
            self.output_partitions,
            self.source_partitions,
            partitions,
            self._end_offset,
            self.progress_interval,
        )

    def shutdown(self) -> None:
        self.producer.close()
        self.offsets_client.close()


class ExtractErrorsStrategyFactory(_ExtractStrategyFactory):
    def __init__(self, progress_interval_seconds: float) -> None:
        super().__init__(Topic.EVENTS, extract_error_payload, progress_interval_seconds)


class ExtractSpansStrategyFactory(_ExtractStrategyFactory):
    def __init__(self, progress_interval_seconds: float) -> None:
        super().__init__(Topic.SNUBA_ITEMS, extract_span_payload, progress_interval_seconds)


def _log_observations(message: Message[KafkaPayload]) -> None:
    decoded = decode_message(message.payload.value)
    if isinstance(decoded, Progress):
        return
    for observation in decoded.observations:
        logger.info("ad2.observation", extra=observation.to_dict())


class LogObservationsStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    def __init__(self) -> None:
        _ensure_topic(OBSERVATIONS_TOPIC)

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        return RunTask(function=_log_observations, next_step=CommitOffsets(commit))


class _DeliveryCommitter:
    """Commit offsets only once everything produced before them is acknowledged."""

    def __init__(self, commit: Commit) -> None:
        self.commit = commit
        self.pending: deque[
            tuple[list[ProducerFuture[BrokerValue[KafkaPayload]]], dict[Partition, int]]
        ] = deque()

    def add(
        self,
        futures: list[ProducerFuture[BrokerValue[KafkaPayload]]],
        offsets: dict[Partition, int],
    ) -> None:
        if not offsets:
            return
        if not futures and self.pending:
            # Nothing new was produced, so these offsets wait on the same deliveries as the last.
            self.pending[-1] = (self.pending[-1][0], offsets)
        else:
            self.pending.append((futures, offsets))

    def commit_delivered(self, force: bool = False) -> None:
        delivered: dict[Partition, int] | None = None
        while self.pending and all(future.done() for future in self.pending[0][0]):
            futures, offsets = self.pending.popleft()
            for future in futures:
                future.result()  # Raise if a delivery failed, rather than commit past it.
            delivered = offsets
        if delivered is not None:
            self.commit(delivered, force=force)

    def join(self, timeout: float | None) -> None:
        deadline = None if timeout is None else time.monotonic() + timeout
        while any(not f.done() for futures, _ in self.pending for f in futures):
            if deadline is not None and time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        self.commit_delivered(force=True)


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
        input_partitions: int,
        producer: Producer[KafkaPayload],
        output_topic: ArroyoTopic,
        output_partitions: int,
    ) -> None:
        self.state = state
        self.lateness = lateness
        self.committer = _DeliveryCommitter(commit)
        self.input_topic = input_topic
        self.input_partitions = input_partitions
        self.producer = producer
        self.output_topic = output_topic
        self.output_partitions = output_partitions

    def submit(self, message: Message[KafkaPayload | FilteredPayload]) -> None:
        value = message.value
        assert isinstance(value, BrokerValue)
        state = self.state.partitions[value.partition.index]
        decoded: ObservationBatch | Progress | None = None
        if not isinstance(message.payload, FilteredPayload):
            try:
                decoded = decode_message(message.payload.value)
            except Exception:
                logger.exception("ad2.aggregate.decode_failed")
        if isinstance(decoded, Progress):
            state.apply_progress(value.offset, decoded)
        else:
            observations = decoded.observations if decoded is not None else []
            late, early = state.late, state.early
            state.apply_observations(value.offset, _timestamp_ms(value), observations)
            if (state.late, state.early) != (late, early):
                logger.info(
                    "ad2.aggregate.dropped",
                    extra={
                        "partition": value.partition.index,
                        "late": state.late - late,
                        "early": state.early - early,
                    },
                )

    def poll(self) -> None:
        self._close()
        self.committer.commit_delivered()

    def _close(self) -> None:
        futures: list[ProducerFuture[BrokerValue[KafkaPayload]]] = []
        offsets: dict[Partition, int] = {}
        for index, partition_state in self.state.partitions.items():
            closed_before = partition_state.closed_before
            closed = partition_state.close(self.lateness)
            source = Source(topic=self.input_topic.name, partition=index)
            for partial in project_partials(closed, source, partition_state.width_ms):
                key = str(partial.project_id).encode("ascii")
                payload = self._payload(key, SeriesMessage(partial=partial))
                futures.append(self.producer.produce(self.output_topic, payload))
            if partition_state.closed_before != closed_before:
                progress = closed_progress(partition_state, source, self.input_partitions)
                payload = self._payload(None, SeriesMessage(progress=progress))
                for output_index in range(self.output_partitions):
                    output = Partition(self.output_topic, output_index)
                    futures.append(self.producer.produce(output, payload))
            offsets[Partition(self.input_topic, index)] = partition_state.low_water()
        self.committer.add(futures, offsets)

    @staticmethod
    def _payload(key: bytes | None, message: SeriesMessage) -> KafkaPayload:
        return KafkaPayload(key, message.json(exclude_none=True).encode(), [])

    def join(self, timeout: float | None = None) -> None:
        self._close()
        self.committer.join(timeout)

    def close(self) -> None:
        pass

    def terminate(self) -> None:
        pass


class AggregateObservationsStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    def __init__(
        self, lateness_seconds: int, buckets_per_minute: int, source_topics: Sequence[str]
    ) -> None:
        self.input_topic = ArroyoTopic(_ensure_topic(OBSERVATIONS_TOPIC))
        self.input_partitions = _partition_count(OBSERVATIONS_TOPIC)
        self.output_topic = ArroyoTopic(_ensure_topic(SERIES_BUCKETS_TOPIC))
        self.output_partitions = _partition_count(SERIES_BUCKETS_TOPIC)
        self.producer: KafkaProducer = get_arroyo_producer(
            "sentry.anomaly_detection.streaming.aggregate", SERIES_BUCKETS_TOPIC
        )
        self.lateness = timedelta(seconds=lateness_seconds)
        # Outlives the strategy, which arroyo recreates on every assignment change.
        self.state = AggregatorState(
            width_ms=bucket_width_ms(buckets_per_minute),
            source_topics=[
                get_topic_definition(Topic(name))["real_topic_name"] for name in source_topics
            ],
        )

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        self.state.assign({partition.index: offset for partition, offset in partitions.items()})
        return AggregateObservations(
            self.state,
            self.lateness,
            commit,
            self.input_topic,
            self.input_partitions,
            self.producer,
            self.output_topic,
            self.output_partitions,
        )

    def shutdown(self) -> None:
        self.producer.close()


def _log_series_message(message: Message[KafkaPayload]) -> None:
    decoded = SeriesMessage.parse_raw(message.payload.value)
    if decoded.progress is not None:
        logger.info("ad2.series_progress", extra=decoded.progress.dict())
    partial = decoded.partial
    if partial is None:
        return
    for row in partial.rows():
        logger.info(
            "ad2.series_bucket",
            extra={
                "start": row.ts.isoformat(),
                "width_ms": partial.width_ms,
                "source_partition": partial.source.partition,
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
        return RunTask(function=_log_series_message, next_step=CommitOffsets(commit))


class DetectEpisodes(ProcessingStrategy[KafkaPayload]):
    """Apply closed buckets to `state`, and produce what its detectors find as minutes complete.

    Offsets are the low-water ones that rebuild the history, and like the aggregator's are
    committed only once everything produced before them is acknowledged.
    """

    def __init__(
        self,
        state: DetectorState,
        config: RateShiftTrackerConfig,
        commit: Commit,
        input_topic: ArroyoTopic,
        input_partitions: int,
        producer: Producer[KafkaPayload],
        output_topic: ArroyoTopic,
        output_partitions: int,
    ) -> None:
        self.state = state
        self.config = config
        self.committer = _DeliveryCommitter(commit)
        self.input_topic = input_topic
        self.input_partitions = input_partitions
        self.producer = producer
        self.output_topic = output_topic
        self.output_partitions = output_partitions
        # Produced since offsets were last queued.
        self.futures: list[ProducerFuture[BrokerValue[KafkaPayload]]] = []

    def submit(self, message: Message[KafkaPayload]) -> None:
        value = message.value
        assert isinstance(value, BrokerValue)
        index = value.partition.index
        history = self.state.history.partitions[index]
        try:
            decoded = SeriesMessage.parse_raw(message.payload.value)
        except Exception:
            logger.exception("ad2.detect.decode_failed")
            return
        if decoded.partial is not None:
            history.apply_partial(value.offset, decoded.partial)
        elif decoded.progress is not None and history.apply_progress(
            value.offset, decoded.progress
        ):
            self._advance(index)

    def _advance(self, index: int) -> None:
        checked_through_ms = self.state.checked_through_ms(index)
        for event in self.state.advance(index, self.config):
            key = str(event.organization_id).encode("ascii")
            payload = self._payload(key, EpisodeMessage(event=event))
            self.futures.append(self.producer.produce(self.output_topic, payload))
        through_ms = self.state.checked_through_ms(index)
        if through_ms is None or through_ms == checked_through_ms:
            return
        progress = Progress(
            source=Source(topic=self.input_topic.name, partition=index),
            through_ms=through_ms,
            source_partitions=self.input_partitions,
        )
        payload = self._payload(None, EpisodeMessage(progress=progress))
        for output_index in range(self.output_partitions):
            output = Partition(self.output_topic, output_index)
            self.futures.append(self.producer.produce(output, payload))

    @staticmethod
    def _payload(key: bytes | None, message: EpisodeMessage) -> KafkaPayload:
        return KafkaPayload(key, message.json(exclude_none=True).encode(), [])

    def poll(self) -> None:
        self._queue_offsets()
        self.committer.commit_delivered()

    def _queue_offsets(self) -> None:
        offsets = {
            Partition(self.input_topic, index): history.low_water()
            for index, history in self.state.history.partitions.items()
        }
        self.committer.add(self.futures, offsets)
        self.futures = []

    def join(self, timeout: float | None = None) -> None:
        self._queue_offsets()
        self.committer.join(timeout)

    def close(self) -> None:
        pass

    def terminate(self) -> None:
        pass


class DetectEpisodesStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    def __init__(self, min_requests: float) -> None:
        self.config = RateShiftTrackerConfig(min_requests=min_requests)
        self.input_topic = ArroyoTopic(_ensure_topic(SERIES_BUCKETS_TOPIC))
        self.input_partitions = _partition_count(SERIES_BUCKETS_TOPIC)
        self.output_topic = ArroyoTopic(_ensure_topic(EPISODES_TOPIC))
        self.output_partitions = _partition_count(EPISODES_TOPIC)
        self.producer: KafkaProducer = get_arroyo_producer(
            "sentry.anomaly_detection.streaming.detect", EPISODES_TOPIC
        )
        # Outlives the strategy, which arroyo recreates on every assignment change.
        self.state = DetectorState(
            history=HistoryState(
                window_ms=rate_shift_window_minutes(self.config) * MINUTE_MS,
                source_topics=[get_topic_definition(OBSERVATIONS_TOPIC)["real_topic_name"]],
            )
        )

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        self.state.assign({partition.index: offset for partition, offset in partitions.items()})
        return DetectEpisodes(
            self.state,
            self.config,
            commit,
            self.input_topic,
            self.input_partitions,
            self.producer,
            self.output_topic,
            self.output_partitions,
        )

    def shutdown(self) -> None:
        self.producer.close()


def _log_episode_message(message: Message[KafkaPayload]) -> None:
    decoded = EpisodeMessage.parse_raw(message.payload.value)
    if decoded.progress is not None:
        logger.info("ad2.episode_progress", extra=decoded.progress.dict())
    event = decoded.event
    if event is None:
        return
    episode = event.episode
    logger.info(
        "ad2.episode",
        extra={
            "organization_id": event.organization_id,
            "action": event.action,
            "minute": event.minute.isoformat(),
            "series": str(episode.series_key),
            "change_type": episode.change_type.value,
            "start": episode.start.isoformat(),
            "ended_at": episode.ended_at.isoformat() if episode.ended_at else None,
            "expected": episode.expected,
            "actual": episode.actual,
            "peak_ratio": episode.peak_ratio,
            "confidence": episode.confidence,
        },
    )


class LogEpisodesStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    def __init__(self) -> None:
        _ensure_topic(EPISODES_TOPIC)

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        return RunTask(function=_log_episode_message, next_step=CommitOffsets(commit))
