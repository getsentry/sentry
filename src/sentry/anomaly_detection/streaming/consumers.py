"""Dev consumers for streaming AD2 extraction.

`ad2-extract-errors` and `ad2-extract-spans` read `events` and `snuba-items`,
translate what AD2 measures into observations and produce them to
`ad2-observations`: one message per input message that has any, keyed by project
ID. `ad2-log-observations` reads that topic and logs each observation.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence

from arroyo.backends.abstract import Producer
from arroyo.backends.kafka import KafkaPayload, KafkaProducer
from arroyo.processing.strategies.abstract import ProcessingStrategy, ProcessingStrategyFactory
from arroyo.processing.strategies.commit import CommitOffsets
from arroyo.processing.strategies.produce import Produce
from arroyo.processing.strategies.run_task import RunTask
from arroyo.types import FILTERED_PAYLOAD, Commit, FilteredPayload, Message, Partition
from arroyo.types import Topic as ArroyoTopic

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


def _observations_topic() -> tuple[str, str]:
    """The cluster and real name of the observations topic, created if it doesn't exist."""
    definition = get_topic_definition(OBSERVATIONS_TOPIC)
    # The topic isn't in sentry-kafka-schemas, so devserver doesn't create it.
    create_topics(definition["cluster"], [definition["real_topic_name"]])
    return definition["cluster"], definition["real_topic_name"]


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
        _, topic = _observations_topic()
        self.topic = ArroyoTopic(topic)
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
        _observations_topic()

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        return RunTask(function=_log_observations, next_step=CommitOffsets(commit))
