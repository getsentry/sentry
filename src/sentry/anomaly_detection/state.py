"""Each organization's anomaly evaluator state, kept in Redis.

Anomaly detection runs once per organization per minute. Each run evaluates every project
for the same minutes, because anomalies are correlated across projects. The result is
stored as one value per organization: a bookmark for the next minute to evaluate, plus a
checkpoint (see `sentry.anomaly_detection.checkpoint.codec`). The checkpoint holds the
minute series each detector still needs, the stored shapes of series the next day's
shapes may not cover, and the evaluator state: deviation and rate-shift trackers,
novelty, cross-project correlation, admission, the last decision published per anomaly,
and pending new-issue episodes. One value means one atomic write, so all projects always
resume from the same minute.

State expires when it stops advancing: its organization stopped evaluating, and a later
run would discard a checkpoint that stale anyway.

Key space
---------
Every anomaly detection key in this cluster is `anomaly-detection:{<org_id>}:...`.
The braces are a Redis Cluster hash tag, so all of an organization's keys share one slot
and multi-key commands (`MGET`, `MULTI`) work across them:

    anomaly-detection:{<org_id>}:state:v1
        this module; TTL `STATE_TTL` (1 day), refreshed on every write.
        8-byte big-endian signed epoch seconds of the next minute, then the
        checkpoint blob (zlib-compressed msgpack, versioned by `CHECKPOINT_VERSION`).
    anomaly-detection:{<org_id>}:shape:v1:<YYYY-MM-DD>
        inputs.shapes; TTL `SHAPE_TTL` (2 days).
        zlib-compressed msgpack of the day's hour-of-day shapes per series, the
        projects they cover, and per-service user medians.
    anomaly-detection:{<org_id>}:shape-part:v1:<YYYY-MM-DD>:<project_id>
        inputs.shapes; TTL 1 day.
        One project's part of the day's shapes, in the same format, kept so a build that
        fails partway resumes after the projects it finished.
    anomaly-detection:{<org_id>}:environments:v2:<project_id>:<errors|spans>:<granularity_secs>
        inputs.measurements; TTL 10 minutes.
        msgpack of a project's environment ranking over the lookback and the end of the
        window it covers: `errors` stores the ranked names, `spans` the request count
        per environment.

Locks such as the daily shape build's (`anomaly-detection:shape-build:<org_id>:<date>`)
live in the locks backend, not this cluster, and are outside this key space.

Rules for adding keys:

- Tag only the organization id, so every key an organization's run touches shares its
  slot and `state` commits every project in one write.
- Put format versions in the suffix (`state:v1`, `shape:v1`), so a format change
  starts fresh and the old keys expire on their own.
- Give every key a TTL, refreshed by its writer if it must outlive one. A cluster can't
  cheaply list an organization's keys, so cleanup is deleting known names and letting
  the rest expire.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from django.conf import settings
from sentry_redis_tools.clients import RedisCluster, StrictRedis
from sentry_sdk import traces

from sentry.anomaly_detection.contracts import Minute, as_minute
from sentry.utils import redis

# How long state is kept after its last write.
STATE_TTL = timedelta(days=1)

_NAMESPACE = "anomaly-detection"

# The stored value is the next minute as big-endian epoch seconds, then the checkpoint.
_NEXT_MINUTE_HEADER = struct.Struct(">q")


@dataclass(frozen=True)
class AnomalyDetectionState:
    next_minute: Minute  # The first minute the evaluator hasn't evaluated, in UTC.
    checkpoint: bytes  # see sentry.anomaly_detection.checkpoint.codec


def client() -> RedisCluster[bytes] | StrictRedis[bytes]:
    return redis.redis_clusters.get_binary(settings.SENTRY_ANOMALY_DETECTION_REDIS_CLUSTER)


def org_key(organization_id: int, *parts: str) -> str:
    """A key in the organization's hash-tagged slot; see "Key space" above."""
    return ":".join((_NAMESPACE, f"{{{organization_id}}}", *parts))


def _key(organization_id: int) -> str:
    return org_key(organization_id, "state", "v1")


@traces.trace
def get_state(organization_id: int) -> AnomalyDetectionState | None:
    value = client().get(_key(organization_id))

    if value is None:
        return None

    (seconds,) = _NEXT_MINUTE_HEADER.unpack_from(value)

    return AnomalyDetectionState(
        next_minute=as_minute(datetime.fromtimestamp(seconds, UTC)),
        checkpoint=value[_NEXT_MINUTE_HEADER.size :],
    )


@traces.trace
def set_state(organization_id: int, *, next_minute: Minute, checkpoint: bytes) -> None:
    """
    Replace the organization's state and restart its TTL.

    The caller must hold the organization's evaluation lease, so no other worker writes
    between its read and this write.
    """
    if next_minute.tzinfo is None:
        raise ValueError("Anomaly detection state minutes must be timezone-aware")

    client().set(
        _key(organization_id),
        _NEXT_MINUTE_HEADER.pack(int(next_minute.timestamp())) + checkpoint,
        ex=STATE_TTL,
    )


def delete_state(organization_id: int) -> None:
    client().delete(_key(organization_id))
