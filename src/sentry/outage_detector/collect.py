from __future__ import annotations

import atexit
import logging
import os
import random
import threading
import time
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import sentry_sdk
from django.conf import settings

from sentry import options
from sentry.outage_detector.classify import (
    SkipReason,
    SpanCall,
    classify_span,
    host_from_url,
)
from sentry.outage_detector.domains import add_domains, registered_domain
from sentry.outage_detector.keys import (
    BUCKET_TTL_SECONDS,
    bucket_key,
    bucket_start,
    count_field,
    volume_key,
)
from sentry.outage_detector.outcomes import Outcome
from sentry.utils import metrics, redis

if TYPE_CHECKING:
    from sentry.spans.consumers.process.factory import (
        OutageDetectorSpanAttributes,
        OutageDetectorSpanEvent,
        StatusCodeAttributeValue,
    )

logger = logging.getLogger(__name__)

FLUSH_BACKOFF_SECONDS = 10.0
# A failed flush drops its counts, so pending keys only pile up if the flush thread is stuck.
# Past this many, drop whole batches so memory can't keep growing.
MAX_PENDING_KEYS = 50_000
MAX_PENDING_DOMAIN_ORGS = 10_000
# Wake the flush thread at least this often so a lowered interval kicks in quickly.
MAX_FLUSH_WAIT_SECONDS = 10.0
ERROR_LOG_EVERY_SECONDS = 60.0
MAX_FUTURE_SECONDS = 60
# The detector has usually scored a window by this long after it ends, so later counts miss it.
LATE_AFTER_SECONDS = 180
AGE_SAMPLE_RATE = 0.01
MAX_PENDING_AGES = 1000
HTTP_CLIENT_OP = "http.client"
# The Python SDK's boto3 span wraps an httplib span per attempt, and only the httplib span always
# has the status code. Count the call from that one.
BOTO3_ORIGIN = "auto.http.boto3"
# Python SDKs before 2.7.0 set no origin on that span, but always name it `aws.{service}.{operation}`.
PYTHON_SDK_PREFIX = "sentry.python"
OLD_BOTO3_DESCRIPTION_PREFIX = "aws."
# Metrics can't carry an SDK name, so log a few of the spans we can't explain.
UNLISTED_SDK_LOG_RATE = 0.001
NO_RESP_LOG_RATE = 0.01
NO_URL_LOG_RATE = 0.001
MAX_LOGGED_VALUE_LENGTH = 64
UNLISTED_SDK_REASONS = (SkipReason.UNLISTED_SDK_NO_PLATFORM, SkipReason.NO_SDK_OR_PLATFORM)
HTTP_METHODS = frozenset(
    ("GET", "HEAD", "POST", "PUT", "DELETE", "CONNECT", "OPTIONS", "TRACE", "PATCH")
)


@dataclass(frozen=True)
class CollectConfig:
    window_seconds: int
    rollout: float
    flush_interval_seconds: float
    domain_sample_rate: float
    age_sample_rate: float = AGE_SAMPLE_RATE

    def includes(self, org_id: int) -> bool:
        return org_id % 100 < self.rollout * 100


def collect_config() -> CollectConfig | None:
    """None when collect is off. Read it once per batch, not per span."""
    if not options.get("outage_detector.collect"):
        return None
    window_seconds = options.get("outage_detector.window_seconds")
    if window_seconds < 1:
        metrics.incr("outage_detector.collect.bad_window")
        return None
    return CollectConfig(
        window_seconds=window_seconds,
        rollout=options.get("outage_detector.collect.rollout"),
        flush_interval_seconds=options.get("outage_detector.collect.flush_interval_seconds"),
        domain_sample_rate=options.get("outage_detector.domain_ranking.sample_rate"),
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


def is_http_client(span: OutageDetectorSpanEvent) -> bool:
    attributes = span.attributes
    return (
        attributes is not None
        and attributes.op is not None
        and attributes.op.value == HTTP_CLIENT_OP
    )


def is_boto3_parent(attributes: OutageDetectorSpanAttributes) -> bool:
    origin = attributes.origin.value if attributes.origin else None
    if origin:
        return origin == BOTO3_ORIGIN
    sdk_name = attributes.sdk_name.value if attributes.sdk_name else None
    description = attributes.description.as_str if attributes.description else None
    return (
        sdk_name is not None
        and sdk_name.startswith(PYTHON_SDK_PREFIX)
        and description is not None
        and description.startswith(OLD_BOTO3_DESCRIPTION_PREFIX)
    )


def no_response_skip_reason(attributes: OutageDetectorSpanAttributes) -> SkipReason | None:
    """Why a call with no status code we can read shouldn't count as no_resp, if it shouldn't."""
    for status_code in (attributes.http_status_code, attributes.sentry_status_code):
        if status_code is not None and status_code.is_scrubbed:
            return SkipReason.SCRUBBED_STATUS
    return None


@dataclass
class BatchCounts:
    fields: Counter[tuple[str, str]] = field(default_factory=Counter)
    # Calls per class and window, whatever the dependency. The detector uses it to tell
    # when a window has enough data to score.
    volume: Counter[str] = field(default_factory=Counter)
    skipped: Counter[SkipReason] = field(default_factory=Counter)
    # Counted calls by (class, outcome, vendor).
    calls: Counter[tuple[str, Outcome, str]] = field(default_factory=Counter)
    # A sample of (class, outcome, seconds from the call's end to when we counted it).
    ages: list[tuple[str, Outcome, float]] = field(default_factory=list)
    # (domain, org) pairs from sampled calls to unlisted domains. They feed the domain ranking.
    domain_orgs: set[tuple[str, int]] = field(default_factory=set)
    late: int = 0
    dropped: int = 0
    domain_dropped: int = 0

    def merge(self, other: BatchCounts) -> None:
        if len(self.fields) + len(self.volume) < MAX_PENDING_KEYS:
            self.fields.update(other.fields)
            self.volume.update(other.volume)
        else:
            # Each call adds 1 to exactly one field.
            self.dropped += other.fields.total()
        for pair in other.domain_orgs:
            if pair in self.domain_orgs or len(self.domain_orgs) < MAX_PENDING_DOMAIN_ORGS:
                self.domain_orgs.add(pair)
            else:
                self.domain_dropped += 1
        self.skipped.update(other.skipped)
        self.calls.update(other.calls)
        self.ages.extend(other.ages[: MAX_PENDING_AGES - len(self.ages)])
        self.late += other.late
        self.dropped += other.dropped
        self.domain_dropped += other.domain_dropped


class CountFlusher:
    """Holds a process's counts until a background thread writes them to Redis.

    Callers never wait on Redis, and counting keeps going during a flush.
    """

    def __init__(self, background: bool = True) -> None:
        self._background = background
        self._interval = 1.0
        self._next_error_log_at = 0.0
        self._next_drop_log_at = 0.0
        self._reset()
        if background:
            atexit.register(self.stop)

    def add(self, counts: BatchCounts, config: CollectConfig) -> None:
        with self._lock:
            self._interval = config.flush_interval_seconds
            self._pending.merge(counts)
            if (
                self._background
                and not self._stop.is_set()
                and (self._thread is None or not self._thread.is_alive())
            ):
                if self._thread is not None:
                    metrics.incr("outage_detector.collect.flush_thread_restarted")
                self._start_thread()

    def _reset(self) -> None:
        self._lock = threading.Lock()
        self._flush_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._pending = BatchCounts()

    def _start_thread(self) -> None:
        self._thread = threading.Thread(target=self._run, name="outage-detector-flush", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            # Don't hold up shutdown for a flush stuck on Redis.
            self._thread.join(timeout=1.0)

    def _run(self) -> None:
        # The SDK gives this thread the scope of whatever task or batch started it. Clear it so
        # that caller's tags and span don't end up on every flush.
        sentry_sdk.get_isolation_scope().clear()
        sentry_sdk.get_current_scope().clear()
        stop = self._stop
        while not stop.wait(min(max(self._interval, 0.1), MAX_FLUSH_WAIT_SECONDS)):
            try:
                ok = self.flush()
            except Exception:
                logger.exception("outage_detector.collect.flush_thread_error")
                ok = False
            if not ok and stop.wait(FLUSH_BACKOFF_SECONDS):
                return

    def flush(self) -> bool:
        """Write and clear the pending counts. A failed write loses them and returns False."""
        with self._flush_lock:
            with self._lock:
                counts, self._pending = self._pending, BatchCounts()

            for reason, count in counts.skipped.items():
                metrics.incr(
                    "outage_detector.collect.skipped", amount=count, tags={"reason": reason}
                )
            for (client_class, outcome, vendor), count in counts.calls.items():
                metrics.incr(
                    "outage_detector.collect.calls",
                    amount=count,
                    tags={"class": client_class, "outcome": outcome, "vendor": vendor},
                )
            for client_class, outcome, age in counts.ages:
                metrics.distribution(
                    "outage_detector.collect.call_age",
                    age,
                    tags={"class": client_class, "outcome": outcome},
                    unit="second",
                )
            if counts.late:
                metrics.incr("outage_detector.collect.late", amount=counts.late)
            if counts.dropped:
                metrics.incr("outage_detector.collect.dropped", amount=counts.dropped)
                if time.monotonic() >= self._next_drop_log_at:
                    self._next_drop_log_at = time.monotonic() + ERROR_LOG_EVERY_SECONDS
                    logger.error(
                        "outage_detector.collect.dropped", extra={"dropped": counts.dropped}
                    )
            if counts.domain_dropped:
                metrics.incr(
                    "outage_detector.collect.domain_dropped",
                    amount=counts.domain_dropped,
                    tags={"reason": "pending_cap"},
                )

            if counts.fields or counts.volume:
                try:
                    with metrics.timer("outage_detector.collect.flush"):
                        write_counts(
                            settings.SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER,
                            counts.fields,
                            counts.volume,
                        )
                except Exception as error:
                    metrics.incr("outage_detector.collect.flush_error")
                    if counts.domain_orgs:
                        metrics.incr(
                            "outage_detector.collect.domain_dropped",
                            amount=len(counts.domain_orgs),
                            tags={"reason": "flush_error"},
                        )
                    self._log_flush_error("outage_detector.collect.flush_error", error)
                    return False
                metrics.incr("outage_detector.collect.flushed_fields", amount=len(counts.fields))
            # Do this after the counts, in its own try, so a ranking error doesn't lose this
            # flush's counts.
            if counts.domain_orgs:
                try:
                    add_domains(
                        settings.SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER,
                        counts.domain_orgs,
                        datetime.now(UTC),
                    )
                except Exception as error:
                    metrics.incr("outage_detector.collect.domain_flush_error")
                    self._log_flush_error("outage_detector.collect.domain_flush_error", error)
            return True

    def _log_flush_error(self, message: str, error: Exception) -> None:
        # Log only the error type: a traceback's frame locals hold the pending (domain, org) pairs.
        if time.monotonic() >= self._next_error_log_at:
            self._next_error_log_at = time.monotonic() + ERROR_LOG_EVERY_SECONDS
            logger.error(message, extra={"error": type(error).__name__})


def span_url(attributes: OutageDetectorSpanAttributes) -> str | None:
    # Relay only sets url.full on spans sent one at a time. In transactions, many SDKs put the
    # URL in another attribute or only in a description like `GET https://...`.
    if attributes.url_full is not None and attributes.url_full.value:
        return attributes.url_full.value
    for attribute in (attributes.http_url, attributes.url):
        if attribute is not None and attribute.as_str:
            return attribute.as_str
    description = None if attributes.description is None else attributes.description.as_str
    if description is None:
        return None
    method, _, url = description.partition(" ")
    if method in HTTP_METHODS and url.startswith(("http://", "https://")):
        return url
    return None


def _short(value: str | None) -> str | None:
    return value if value is None else value[:MAX_LOGGED_VALUE_LENGTH]


def _raw_status(attribute: StatusCodeAttributeValue | None) -> str | None:
    """The attribute's value as sent, or None when the span doesn't have the attribute."""
    return None if attribute is None else repr(attribute.value)[:MAX_LOGGED_VALUE_LENGTH]


count_flusher = CountFlusher()
# A forked child doesn't get the parent's threads, and it could get a lock the flush thread
# was holding. Give it a fresh flusher.
os.register_at_fork(after_in_child=count_flusher._reset)
_next_error_log_at = 0.0


def count_spans(
    flusher: CountFlusher,
    config: CollectConfig,
    spans: Iterable[OutageDetectorSpanEvent],
    now: float,
) -> None:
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
                logger.exception("outage_detector.collect.count_error")
            errors += 1
    if errors:
        metrics.incr("outage_detector.collect.count_error", amount=errors)
    flusher.add(counts, config)


def count_span(
    counts: BatchCounts, config: CollectConfig, span: OutageDetectorSpanEvent, now: float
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
    if is_boto3_parent(attributes):
        counts.skipped[SkipReason.BOTO3_PARENT] += 1
        return

    status_code = None
    if attributes.http_status_code is not None:
        status_code = attributes.http_status_code.as_int
    if status_code is None and attributes.sentry_status_code is not None:
        status_code = attributes.sentry_status_code.as_int

    url = span_url(attributes)
    sdk_name = attributes.sdk_name.value if attributes.sdk_name else None
    platform = attributes.platform.value if attributes.platform else None
    origin = attributes.origin.value if attributes.origin else None
    sentry_status = attributes.sentry_status.as_str if attributes.sentry_status else None
    call = classify_span(
        SpanCall(
            url=url,
            status_code=status_code,
            sdk_name=sdk_name,
            platform=platform,
            origin=origin,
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
        if call in UNLISTED_SDK_REASONS and random.random() < UNLISTED_SDK_LOG_RATE:
            logger.info(
                "outage_detector.collect.sample.unlisted_sdk",
                extra={
                    "reason": call.value,
                    "sdk_name": _short(sdk_name),
                    "platform": _short(platform),
                    "organization_id": span.organization_id,
                    "project_id": span.project_id,
                },
            )
        elif call is SkipReason.NO_URL and random.random() < NO_URL_LOG_RATE:
            logger.info(
                "outage_detector.collect.sample.no_url",
                extra={
                    "sdk_name": _short(sdk_name),
                    "platform": _short(platform),
                    "origin": _short(origin),
                    "sentry_status": _short(sentry_status),
                    "organization_id": span.organization_id,
                    "project_id": span.project_id,
                },
            )
        elif (
            call is SkipReason.NOT_LISTED
            and url is not None
            and config.domain_sample_rate
            and random.random() < config.domain_sample_rate
        ):
            host = host_from_url(url)
            domain = registered_domain(host) if host is not None else None
            if domain is not None:
                counts.domain_orgs.add((domain, span.organization_id))
        return

    if call.outcome is Outcome.NO_RESPONSE:
        no_response_skip = no_response_skip_reason(attributes)
        if no_response_skip is not None:
            counts.skipped[no_response_skip] += 1
            return

    class_name = call.client_class.name
    bucket = add_call(
        counts,
        config,
        span.end_timestamp,
        now,
        class_name,
        call.dependency,
        span.organization_id,
        span.project_id,
        call.outcome,
        call.weight,
    )
    counts.volume[volume_key(config.window_seconds, class_name, bucket)] += 1
    if call.outcome is Outcome.NO_RESPONSE and random.random() < NO_RESP_LOG_RATE:
        # Never log the URL or the span name. They can hold customer data.
        logger.info(
            "outage_detector.collect.sample.no_resp",
            extra={
                "sdk_name": _short(sdk_name),
                "platform": _short(platform),
                "origin": _short(origin),
                "client_class": class_name,
                "dependency": call.dependency,
                "http_response_status_code": _raw_status(attributes.http_status_code),
                "sentry_status_code": _raw_status(attributes.sentry_status_code),
                "span_status": _short(span.status),
                "sentry_status": _short(sentry_status),
                "duration_ms": round((span.end_timestamp - span.start_timestamp) * 1000),
                "organization_id": span.organization_id,
                "project_id": span.project_id,
                "trace_id": span.trace_id,
                "span_id": span.span_id,
            },
        )


def add_call(
    counts: BatchCounts,
    config: CollectConfig,
    timestamp: float,
    now: float,
    client_class: str,
    dependency: str,
    org_id: int,
    project_id: int,
    outcome: Outcome,
    weight: int,
) -> int:
    """Count one call in its window, and return the window's start."""
    bucket = bucket_start(timestamp, config.window_seconds)
    if now - (bucket + config.window_seconds) > LATE_AFTER_SECONDS:
        counts.late += 1
    key = bucket_key(config.window_seconds, client_class, dependency, bucket)
    counts.fields[(key, count_field(org_id, project_id, outcome, weight))] += 1
    counts.calls[(client_class, outcome, dependency.split("/", 1)[0])] += 1
    if len(counts.ages) < MAX_PENDING_AGES and random.random() < config.age_sample_rate:
        counts.ages.append((client_class, outcome, now - timestamp))
    return bucket
