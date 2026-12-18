"""Facts about one event that streaming AD2 measures, as extraction emits them.

An observation says what happened, not which AD2 series it feeds: aggregation
derives that, so series definitions live in one place.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

import meteorjson as orjson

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


def encode_batch(observations: Sequence[Observation]) -> bytes:
    """Encode the observations from one input message, which all share a project."""
    return orjson.dumps([observation.to_dict() for observation in observations])


def decode_batch(raw: bytes) -> list[Observation]:
    return [Observation.from_dict(data) for data in orjson.loads(raw)]
