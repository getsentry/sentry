"""Tell a detector which minutes it can't trust the data of yet, and what to do about them."""

from __future__ import annotations

import logging
from collections.abc import Collection
from datetime import datetime, timedelta
from enum import StrEnum

from django.utils import timezone

from sentry.ingest_health.counts import Source
from sentry.ingest_health.scoring import Verdict, get_verdicts, minutes_between, score_minutes
from sentry.ingest_health.span_storage import get_stored_through

logger = logging.getLogger(__name__)


class Readiness(StrEnum):
    READY = "ready"
    # Data may still arrive. Look again next minute.
    WAIT = "wait"
    # Data didn't arrive in time. Treat the minute as having no data, never as zero.
    SKIP = "skip"


def get_incomplete_minutes(
    sources: Collection[Source], start: datetime, end: datetime
) -> set[datetime]:
    """The minutes in [start, end) that are missing data in any source.

    A minute without a verdict isn't included, so a fault in the health check never stops detection.
    """
    return {
        minute
        for source in sources
        for minute, verdict in _current_verdicts(source, start, end).items()
        if verdict == Verdict.INCOMPLETE
    }


def get_readiness(
    sources: Collection[Source], start: datetime, end: datetime, max_wait: timedelta
) -> dict[datetime, Readiness]:
    """Whether each minute in [start, end) is ready in every source.

    An incomplete minute is held right away. `max_wait` is how long after it began to give up on
    it. Like `get_incomplete_minutes`, a minute without a verdict is ready.
    """
    now = timezone.now()
    closed_end = now.replace(second=0, microsecond=0)
    readiness = dict.fromkeys(minutes_between(start, end), Readiness.READY)
    for source in sources:
        verdicts = _current_verdicts(source, start, closed_end)
        newest_complete = max(
            (minute for minute, verdict in verdicts.items() if verdict == Verdict.COMPLETE),
            default=None,
        )
        for minute in readiness:
            if verdicts.get(minute) != Verdict.INCOMPLETE:
                continue
            # Once later minutes are complete, this one's data was lost rather than late.
            was_passed = newest_complete is not None and minute < newest_complete
            if was_passed or now - minute >= max_wait:
                readiness[minute] = Readiness.SKIP
            elif readiness[minute] == Readiness.READY:
                readiness[minute] = Readiness.WAIT
    return readiness


def _current_verdicts(source: Source, start: datetime, end: datetime) -> dict[datetime, Verdict]:
    """Stored verdicts, with the incomplete ones checked again.

    Detectors and the scoring task start every minute in no fixed order, so a stored verdict can be
    a minute old. Complete ones still hold, since counts only grow, but an incomplete minute may
    have filled up since.

    For a source counted before Snuba stores it, a minute Snuba hasn't stored past is incomplete
    whatever its count.
    """
    if not source.enabled:
        return {}
    try:
        verdicts = get_verdicts(source, start, end)
        incomplete = [
            minute for minute, verdict in verdicts.items() if verdict == Verdict.INCOMPLETE
        ]
        if incomplete:
            for score in score_minutes(source, min(incomplete), end):
                if score.minute in verdicts:
                    verdicts[score.minute] = score.verdict
        if source.wait_for_snuba:
            verdicts.update(_unstored_minutes(start, end))
        return verdicts
    except Exception:
        logger.exception("ingest_health.read_failed", extra={"source": source.name})
        return {}


def _unstored_minutes(start: datetime, end: datetime) -> dict[datetime, Verdict]:
    """Minutes in [start, end) that Snuba may not have stored all of yet.

    Snuba's progress is by when items were handed to it, which is never before Relay received
    them. So a minute isn't stored until Snuba is past its end. Items handed over later than that
    are the count's job.
    """
    stored_through = get_stored_through()
    if stored_through is None:
        return {}
    return {
        minute: Verdict.INCOMPLETE
        for minute in minutes_between(start, end)
        if minute + timedelta(minutes=1) > stored_through
    }
