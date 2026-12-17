"""Tell a detector which minutes it can't trust the data of yet."""

from __future__ import annotations

import logging
from collections.abc import Collection
from datetime import datetime, timedelta

from sentry.ingest_health.counts import Source
from sentry.ingest_health.scoring import Verdict, get_verdicts, minutes_between, score_minutes
from sentry.ingest_health.span_storage import get_stored_through

logger = logging.getLogger(__name__)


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
