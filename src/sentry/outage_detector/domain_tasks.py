from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta
from typing import cast

from django.conf import settings
from redis import StrictRedis
from sentry_redis_tools.clients import RedisCluster

from sentry import options
from sentry.outage_detector.domains import (
    MAX_RANKED_DOMAINS,
    domain_orgs_key,
    domains_key,
    ranking_week,
)
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import outage_detector_tasks
from sentry.utils import metrics, redis

logger = logging.getLogger(__name__)

_TRIM_CHUNK = 1000
_TRIM_SECONDS = 30
_LOGGED_DOMAINS = 100
# A domain only a few orgs call can point at one customer, so keep it out of the logs.
MIN_LOGGED_ORGS = 5


def _client() -> RedisCluster[str] | StrictRedis[str] | None:
    try:
        return redis.redis_clusters.get(settings.SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER)
    except Exception:
        logger.exception("outage_detector.domain_ranking.no_cluster")
        metrics.incr("outage_detector.domain_ranking.no_cluster")
        return None


@instrumented_task(
    name="sentry.outage_detector.domain_tasks.trim_domain_ranking",
    namespace=outage_detector_tasks,
    silo_mode=SiloMode.CELL,
    processing_deadline_duration=_TRIM_SECONDS * 2,
)
def trim_domain_ranking() -> None:
    """Keep this week's top domains by orgs, and drop the org counts of the rest."""
    if not options.get("outage_detector.collect"):
        return
    client = _client()
    if client is None:
        return

    now = datetime.now(UTC)
    deadline = time.monotonic() + _TRIM_SECONDS
    trimmed = 0
    # Right after a week starts, last week's ranking still has an hour of untrimmed writes.
    for week in sorted({ranking_week(now - timedelta(hours=1)), ranking_week(now)}):
        trimmed += _trim_week(client, week, deadline)
    metrics.incr("outage_detector.domain_ranking.trimmed", amount=trimmed)


@instrumented_task(
    name="sentry.outage_detector.domain_tasks.log_domain_ranking",
    namespace=outage_detector_tasks,
    silo_mode=SiloMode.CELL,
    processing_deadline_duration=30,
)
def log_domain_ranking() -> None:
    """Log this week's top domains by orgs, so we can read the ranking without Redis."""
    if not options.get("outage_detector.collect"):
        return
    client = _client()
    if client is None:
        return

    week = ranking_week(datetime.now(UTC))
    top: list[tuple[str, float]] = client.zrevrangebyscore(
        domains_key(week), "+inf", MIN_LOGGED_ORGS, start=0, num=_LOGGED_DOMAINS, withscores=True
    )
    if top:
        logger.info(
            "outage_detector.domain_ranking",
            extra={"week": week, "domains": [[domain, int(orgs)] for domain, orgs in top]},
        )


def _trim_week(client: RedisCluster[str] | StrictRedis[str], week: str, deadline: float) -> int:
    key = domains_key(week)
    trimmed = 0
    # Pop a chunk at a time to keep each command small. Anything left waits for the next run.
    while time.monotonic() < deadline:
        excess = client.zcard(key) - MAX_RANKED_DOMAINS
        if excess <= 0:
            break
        # The stubs say a list of members, but each item is a (member, score) pair.
        dropped = cast(list[tuple[str, float]], client.zpopmin(key, min(excess, _TRIM_CHUNK)))
        # A writer can re-add a dropped domain with its old count. That domain's next write
        # resets the score to the count of its new HyperLogLog.
        with client.pipeline(transaction=False) as pipe:
            for domain, _ in dropped:
                pipe.unlink(domain_orgs_key(week, domain))
            pipe.execute()
        trimmed += len(dropped)
    return trimmed
