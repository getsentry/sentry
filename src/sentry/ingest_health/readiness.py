"""Tell a detector which minutes it can't trust the data of yet."""

from __future__ import annotations

import logging
from collections.abc import Collection
from datetime import datetime

from sentry.ingest_health.counts import Source
from sentry.ingest_health.scoring import Verdict, get_verdicts, score_minutes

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
        return verdicts
    except Exception:
        logger.exception("ingest_health.read_failed", extra={"source": source.name})
        return {}
