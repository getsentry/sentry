"""What streaming AD2's extraction emits: observations, and progress through its input.

An observation is facts about one event. It says what happened, not which AD2 series
it feeds: aggregation derives that, so series definitions live in one place.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

import meteorjson as orjson
from pydantic import BaseModel

# Dev-only topic, keyed by project ID. It isn't registered in sentry-kafka-schemas.
OBSERVATIONS_TOPIC = "ad2-observations"


class Kind(IntEnum):
    ERROR = 1
    SEGMENT = 2
    DB_SPAN = 3
    HTTP_CLIENT_SPAN = 4


@dataclass(frozen=True)
class Observation:
    project_id: int
    # A missing environment is "", its own scope, never "all environments".
    env: str
    timestamp_ms: int
    received_ms: int
    # Hex event or item ID, for deduplication downstream.
    id: str
    kind: Kind
    # The kind's slice dimension; "" if none.
    dim: str
    # Sample weight, so that summing weights gives EAP's extrapolated count.
    weight: float
    release: str | None = None
    # Stable 64-bit hash of the user tag; the raw user is never forwarded.
    user_hash: int | None = None
    duration_ms: float | None = None
    http_status: int | None = None
    failed_status: bool | None = None
    group_id: int | None = None
    title: str | None = None
    is_new: bool | None = None
    is_regression: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in dataclasses.asdict(self).items() if v is not None}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Observation:
        return cls(**{**data, "kind": Kind(data["kind"])})


class Source(BaseModel):
    """One input partition."""

    topic: str
    partition: int

    class Config:
        frozen = True


class Progress(BaseModel):
    """`source` has been consumed through `through_ms`, in epoch ms of Kafka time.

    A stage sends one for each of its input partitions to every partition of its output
    topic, after everything it produced from that input. Kafka keeps order per partition,
    so a reader that has a source's progress also has all of its data up to that time.
    Reading is complete up to the minimum across all sources.
    """

    source: Source
    through_ms: int
    # Partitions in `source.topic`, so a reader knows how many sources to wait for.
    source_partitions: int


@dataclass(frozen=True)
class ObservationBatch:
    """The observations from one input message. They describe one event, so share a project."""

    source: Source
    observations: list[Observation]


ExtractionMessage = ObservationBatch | Progress


def encode_message(message: ExtractionMessage) -> bytes:
    if isinstance(message, Progress):
        return orjson.dumps({"progress": message.dict()})
    return orjson.dumps(
        {
            "source": message.source.dict(),
            "observations": [observation.to_dict() for observation in message.observations],
        }
    )


def decode_message(raw: bytes) -> ExtractionMessage:
    data: dict[str, Any] = orjson.loads(raw)
    if "progress" in data:
        return Progress.parse_obj(data["progress"])
    return ObservationBatch(
        Source.parse_obj(data["source"]),
        [Observation.from_dict(observation) for observation in data["observations"]],
    )
