from __future__ import annotations

import logging
import time
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.conf import settings

from sentry import options
from sentry.dependency_health.classify import SkipReason, SpanCall, classify_span
from sentry.dependency_health.keys import (
    BUCKET_TTL_SECONDS,
    bucket_key,
    bucket_start,
    count_field,
    volume_key,
)
from sentry.utils import metrics, redis

if TYPE_CHECKING:
    from sentry.spans.consumers.process.factory import DependencyHealthSpanEvent

logger = logging.getLogger(__name__)

ERROR_LOG_EVERY_SECONDS = 60.0
MAX_FUTURE_SECONDS = 60
# The detector has usually scored a window by this long after it ends, so later counts miss it.
LATE_AFTER_SECONDS = 180
HTTP_CLIENT_OP = "http.client"


@dataclass(frozen=True)
class CollectConfig:
    window_seconds: int
    rollout: float
    redis_cluster: str

    def includes(self, org_id: int) -> bool:
        return org_id % 100 < self.rollout * 100


def collect_config() -> CollectConfig | None:
    """None when collect is off. Read it once per batch, not per span."""
    if not options.get("dependency_health.collect"):
        return None
    window_seconds = options.get("dependency_health.window_seconds")
    if window_seconds < 1:
        metrics.incr("dependency_health.collect.bad_window")
        return None
    return CollectConfig(
        window_seconds=window_seconds,
        rollout=options.get("dependency_health.collect.rollout"),
        redis_cluster=settings.SENTRY_DEPENDENCY_HEALTH_REDIS_CLUSTER,
    )


def write_counts(
    cluster: str, fields: Mapping[tuple[str, str], int], volume: Mapping[str, int]
) -> None:
    client = redis.redis_clusters.get(cluster)
    with client.pipeline(transaction=False) as pipe:
        # Expire on every write. A retried write can bring back a key that already expired,
        # and without its own EXPIRE that key would never go away.
        for (key, hash_field), count in fields.items():
            pipe.hincrby(key, hash_field, count)
        for key in {key for key, _ in fields}:
            pipe.expire(key, BUCKET_TTL_SECONDS)
        for key, count in volume.items():
            pipe.incrby(key, count)
            pipe.expire(key, BUCKET_TTL_SECONDS)
        pipe.execute()


def age_skip_reason(timestamp: float, now: float) -> SkipReason | None:
    # An old call would bring back a bucket nobody reads any more, and a future one is clock skew.
    if timestamp < now - BUCKET_TTL_SECONDS:
        return SkipReason.TOO_OLD
    if timestamp > now + MAX_FUTURE_SECONDS:
        return SkipReason.FUTURE
    return None


def is_http_client(span: DependencyHealthSpanEvent) -> bool:
    attributes = span.attributes
    return (
        attributes is not None
        and attributes.op is not None
        and attributes.op.value == HTTP_CLIENT_OP
    )


@dataclass
class BatchCounts:
    fields: Counter[tuple[str, str]] = field(default_factory=Counter)
    # Calls per class and window, whatever the dependency. The detector uses it to tell
    # when a window has enough data to score.
    volume: Counter[str] = field(default_factory=Counter)
    skipped: Counter[SkipReason] = field(default_factory=Counter)
    late: int = 0


_next_error_log_at = 0.0


def count_spans(
    config: CollectConfig, spans: Iterable[DependencyHealthSpanEvent], now: float
) -> BatchCounts:
    global _next_error_log_at
    counts = BatchCounts()
    errors = 0
    for span in spans:
        try:
            count_span(counts, config, span, now)
        except Exception:
            # Log at most once a minute. The metric below counts them all.
            if time.monotonic() >= _next_error_log_at:
                _next_error_log_at = time.monotonic() + ERROR_LOG_EVERY_SECONDS
                logger.exception("dependency_health.collect.count_error")
            errors += 1
    if errors:
        metrics.incr("dependency_health.collect.count_error", amount=errors)
    return counts


def count_span(
    counts: BatchCounts, config: CollectConfig, span: DependencyHealthSpanEvent, now: float
) -> None:
    attributes = span.attributes
    if attributes is None or not is_http_client(span):
        return
    if not config.includes(span.organization_id):
        return
    age_skip = age_skip_reason(span.end_timestamp, now)
    if age_skip is not None:
        counts.skipped[age_skip] += 1
        return

    status_code = None
    if attributes.http_status_code is not None:
        status_code = attributes.http_status_code.as_int
    if status_code is None and attributes.sentry_status_code is not None:
        status_code = attributes.sentry_status_code.as_int

    call = classify_span(
        SpanCall(
            url=attributes.url_full.value if attributes.url_full else None,
            status_code=status_code,
            sdk_name=attributes.sdk_name.value if attributes.sdk_name else None,
            platform=attributes.platform.value if attributes.platform else None,
            client_sample_rate=(
                attributes.client_sample_rate.value if attributes.client_sample_rate else None
            ),
            server_sample_rate=(
                attributes.server_sample_rate.value if attributes.server_sample_rate else None
            ),
        )
    )
    if isinstance(call, SkipReason):
        counts.skipped[call] += 1
        return

    bucket = bucket_start(span.end_timestamp, config.window_seconds)
    if now - (bucket + config.window_seconds) > LATE_AFTER_SECONDS:
        counts.late += 1
    class_name = call.client_class.name
    counts.fields[
        (
            bucket_key(config.window_seconds, class_name, call.dependency, bucket),
            count_field(span.organization_id, span.project_id, call.outcome, call.weight),
        )
    ] += 1
    counts.volume[volume_key(config.window_seconds, class_name, bucket)] += 1
