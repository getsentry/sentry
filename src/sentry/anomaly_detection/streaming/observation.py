"""Facts about one event that streaming AD2 measures, as extraction emits them.

An observation says what happened, not which AD2 series it feeds: aggregation
derives that, so series definitions live in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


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
    # How many events this observation stands for: 1 / (client × server sample
    # rate) for spans, 1 for errors. A count sums weights, matching EAP's
    # extrapolated count(); the number of observations is the sample count. A
    # quantile over duration_ms weights each duration by it, as EAP's
    # sample-weighted extrapolation does; unweighted, it describes only the sample.
    weight: float

    # Spans only.
    duration_ms: float | None = None
    failed_status: bool | None = None
    # Segments only.
    http_status: int | None = None

    # Errors only.
    release: str | None = None
    # Stable 64-bit hash of the user tag; the raw user is never forwarded.
    user_hash: int | None = None
    group_id: int | None = None
    title: str | None = None
    is_new: bool | None = None
    is_regression: bool | None = None
