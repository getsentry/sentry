"""How far Snuba has stored spans, for every organization at once.

Snuba schedules a metric monitor's query for a moment only once every partition of its item queue
is stored past that moment plus a delay. So each span metric monitor result it sends back shows
that everything handed to it by then is stored. Detectors that read storage on their own clock use
this to wait the way metric monitors already do.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sentry import options
from sentry.ingest_health.counts import redis_client

logger = logging.getLogger(__name__)

# subscription_delay_seconds of Snuba's EAP item storages: how far behind storage it schedules.
SUBSCRIPTION_DELAY = timedelta(seconds=60)
# Long enough to keep the newest minute through any Snuba delay a detector would wait out.
_TTL = timedelta(days=1)
_KEY = "ingest-health:span-storage:v1"

# The newest minute this process has recorded. Each process writes once a minute, not per result.
_last_recorded_minute = 0


def record_result(timestamp: datetime) -> None:
    """Record that Snuba ran a span metric monitor's query for `timestamp`."""
    global _last_recorded_minute
    if not options.get("ingest_health.span_storage.enabled"):
        return
    epoch_minute = int(timestamp.timestamp()) // 60
    if epoch_minute <= _last_recorded_minute:
        return
    _last_recorded_minute = epoch_minute
    try:
        with redis_client().pipeline(transaction=False) as pipe:
            # Results arrive in no fixed order, so keep each minute and read the newest.
            pipe.zadd(_KEY, {str(epoch_minute): epoch_minute})
            pipe.zremrangebyscore(_KEY, "-inf", epoch_minute - _TTL // timedelta(minutes=1))
            pipe.expire(_KEY, _TTL)
            pipe.execute()
    except Exception:
        logger.exception("ingest_health.record_span_storage_failed")


def get_stored_through() -> datetime | None:
    """Every span handed to Snuba before this time is stored. None if nothing has been recorded."""
    if not options.get("ingest_health.span_storage.enabled"):
        return None
    newest = redis_client().zrange(_KEY, -1, -1, withscores=True, score_cast_func=int)
    if not newest:
        return None
    [(_, epoch_minute)] = newest
    # A result for any moment in the minute means storage is past that moment plus the delay.
    return datetime.fromtimestamp(epoch_minute * 60, tz=UTC) + SUBSCRIPTION_DELAY
