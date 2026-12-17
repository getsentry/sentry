"""How many items each minute holds, by the minute Relay received them.

Counting by received time means late items still land on the minute they belong to: a delayed
minute starts low and fills up, while a minute whose data was lost stays low.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from sentry_redis_tools.clients import RedisCluster, StrictRedis

from sentry import options
from sentry.utils import redis

# Scoring compares a minute with the same minute of the last 4 weeks.
COUNT_TTL = timedelta(weeks=4, days=1)


def redis_client() -> RedisCluster[str] | StrictRedis[str]:
    return redis.redis_clusters.get(settings.SENTRY_INGEST_HEALTH_REDIS_CLUSTER)


@dataclass(frozen=True)
class Source:
    """A dataset and the place in the pipeline where its items are counted.

    Count as late in the pipeline as possible. Only delays before that place are noticed.
    """

    name: str
    # Kill switch. A source that's off has no verdicts, so it never holds a detector back.
    enabled_option: str
    # Fraction of items to count. Each stands in for the ones skipped, so changing this keeps
    # new counts comparable with past weeks.
    sample_rate: float
    # Counted before Snuba stores the items, so a minute also waits until Snuba has stored past it.
    wait_for_snuba: bool = False

    @property
    def enabled(self) -> bool:
        return options.get(self.enabled_option)

    def count(self, received: Iterable[float]) -> None:
        """Count a sample of items, given the timestamps Relay received them at."""
        if not self.enabled:
            return
        sampled = Counter(
            int(timestamp) // 60 for timestamp in received if random.random() < self.sample_rate
        )
        if not sampled:
            return
        with redis_client().pipeline(transaction=False) as pipe:
            for epoch_minute, count in sampled.items():
                key = self._count_key(epoch_minute)
                pipe.incrby(key, round(count / self.sample_rate))
                pipe.expire(key, COUNT_TTL)
            pipe.execute()

    def get_counts(self, minutes: Sequence[datetime]) -> list[int | None]:
        """The count of each minute so far, or None where nothing was counted."""
        keys = [self._count_key(int(minute.timestamp()) // 60) for minute in minutes]
        return [None if value is None else int(value) for value in redis_client().mget(keys)]

    def _count_key(self, epoch_minute: int) -> str:
        return f"ingest-health:count:v1:{self.name}:{epoch_minute}"


# Errors that Snuba has stored. post_process only runs on events past Snuba's commit log, so a
# delay anywhere between Relay and storage keeps errors from being counted here.
ERRORS_STORED = Source(
    name="errors_stored",
    enabled_option="ingest_health.errors_stored.enabled",
    sample_rate=0.01,
)
# Spans handed over to Snuba, the last step our own code sees. Snuba's own progress covers the
# step after it (see `span_storage`).
SPANS_HANDED_OFF = Source(
    name="spans_handed_off",
    enabled_option="ingest_health.spans_handed_off.enabled",
    sample_rate=0.0001,
    wait_for_snuba=True,
)

SOURCES = (ERRORS_STORED, SPANS_HANDED_OFF)
