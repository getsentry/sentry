"""
Pacing helpers shared by the tasks that bring a provider's repository webhooks up to date.

A fan-out task enqueues one task per repository, staggered so the batch fits the
provider's rate limit. Each repository task then takes capacity from a leaky bucket and
reschedules itself when the bucket is full.
"""

from __future__ import annotations

from math import ceil
from random import randint

from sentry.ratelimits.leaky_bucket import LeakyBucketLimitInfo, LeakyBucketRateLimiter

MAX_RATE_LIMIT_DEFERRALS = 1000
WEBHOOK_RECONCILIATION_RETRY_AFTER_JITTER_SECONDS = 300
WEBHOOK_RECONCILIATION_RATE_LIMIT_JITTER_MIN_SECONDS = 11
WEBHOOK_RECONCILIATION_RATE_LIMIT_JITTER_MAX_SECONDS = 73
WEBHOOK_RECONCILIATION_FANOUT_JITTER_SECONDS = 5
WEBHOOK_RECONCILIATION_FORCED_FANOUT_JITTER_MIN_SECONDS = 11


class WebhookReconciliationRateLimitError(Exception):
    pass


class WebhookReconciliationRedisError(Exception):
    pass


def consume_webhook_reconciliation_capacity(
    key: str, *, burst_limit: int, drip_rate: int, cost: int
) -> LeakyBucketLimitInfo:
    limiter = LeakyBucketRateLimiter(
        burst_limit=burst_limit,
        drip_rate=drip_rate,
        key=key,
        fail_open=False,
    )
    try:
        return limiter.use_and_get_info(incr_by=cost)
    except LeakyBucketRateLimiter.Unavailable as e:
        raise WebhookReconciliationRedisError(
            f"Redis is unavailable for webhook reconciliation rate limiting ({key})"
        ) from e


def check_rate_limit_deferral_budget(rate_limit_deferrals: int) -> None:
    if rate_limit_deferrals >= MAX_RATE_LIMIT_DEFERRALS:
        raise WebhookReconciliationRateLimitError(
            "Webhook reconciliation exceeded its rate-limit deferral budget"
        )


def limiter_wait_countdown(wait_time: float, retry_delay_seconds: int) -> int:
    """Delay before retrying a repository our own leaky bucket turned away."""
    return max(ceil(wait_time), retry_delay_seconds) + randint(
        WEBHOOK_RECONCILIATION_RATE_LIMIT_JITTER_MIN_SECONDS,
        WEBHOOK_RECONCILIATION_RATE_LIMIT_JITTER_MAX_SECONDS,
    )


def retry_after_countdown(retry_after: int) -> int:
    """Delay before retrying a repository the provider rate limited."""
    return max(1, retry_after) + randint(0, WEBHOOK_RECONCILIATION_RETRY_AFTER_JITTER_SECONDS)


def fanout_countdown(
    index: int,
    *,
    cost: int,
    burst_limit: int,
    drip_rate: int,
    force: bool,
    forced_jitter_max_seconds: int,
) -> int | None:
    """
    Delay for the repository at ``index`` in a fan-out, so the batch drains at the
    bucket's drip rate. None means it fits in the initial burst and can run now.
    Forced runs are spread over a wider window so manual repairs don't spike traffic.
    """
    required_capacity = (index + 1) * cost
    if required_capacity <= burst_limit and not force:
        return None

    jitter_min = WEBHOOK_RECONCILIATION_FORCED_FANOUT_JITTER_MIN_SECONDS if force else 0
    jitter_max = (
        forced_jitter_max_seconds if force else WEBHOOK_RECONCILIATION_FANOUT_JITTER_SECONDS
    )
    return max(0, ceil((required_capacity - burst_limit) / drip_rate)) + randint(
        jitter_min, jitter_max
    )
