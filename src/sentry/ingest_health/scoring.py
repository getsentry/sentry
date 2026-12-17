"""Decide whether each recent minute holds about as much data as it normally does."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from statistics import median

from sentry.ingest_health.counts import Source, redis_client

# The same weekday and time, because volume swings far more between days than between weeks.
BASELINE_WEEKS = 4
MIN_BASELINE_WEEKS = 2
# Starting guesses, to be tuned from the dry run. The window smooths out noise, and the minute's
# own threshold catches the start of an outage, which the normal minutes before it would hide.
WINDOW_MINUTES = 5
MIN_WINDOW_FILL = 0.7
MIN_MINUTE_FILL = 0.5

VERDICT_TTL = timedelta(days=1)


class Verdict(StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"


@dataclass(frozen=True)
class Score:
    minute: datetime
    count: int
    expected: float
    verdict: Verdict


def score_minutes(source: Source, start: datetime, end: datetime) -> list[Score]:
    """Score each minute in [start, end), leaving out minutes without enough history."""
    minutes = minutes_between(start - timedelta(minutes=WINDOW_MINUTES - 1), end)
    # A minute with no counter held nothing. That's what a full outage looks like.
    counts = [count or 0 for count in source.get_counts(minutes)]
    expected = _expected_counts(source, minutes)

    scores = []
    for index in range(WINDOW_MINUTES - 1, len(minutes)):
        window = range(index - WINDOW_MINUTES + 1, index + 1)
        minute_expected = expected[index]
        if minute_expected is None:
            continue
        window_count = sum(counts[i] for i in window if expected[i] is not None)
        window_expected = sum(expected[i] or 0 for i in window)
        is_complete = (
            counts[index] >= MIN_MINUTE_FILL * minute_expected
            and window_count >= MIN_WINDOW_FILL * window_expected
        )
        scores.append(
            Score(
                minute=minutes[index],
                count=counts[index],
                expected=minute_expected,
                verdict=Verdict.COMPLETE if is_complete else Verdict.INCOMPLETE,
            )
        )
    return scores


def _expected_counts(source: Source, minutes: Sequence[datetime]) -> list[float | None]:
    """The median count of each minute over the last weeks, or None without enough history.

    Counters keep growing as late items arrive, so a minute that was only delayed has its full
    count by now. The median ignores a single week that lost data.
    """
    weeks = [
        source.get_counts([minute - timedelta(weeks=week) for minute in minutes])
        for week in range(1, BASELINE_WEEKS + 1)
    ]
    expected: list[float | None] = []
    for history in zip(*weeks):
        known = [count for count in history if count is not None]
        expected.append(median(known) if len(known) >= MIN_BASELINE_WEEKS else None)
    return expected


def store_verdicts(source: Source, scores: Sequence[Score]) -> None:
    with redis_client().pipeline(transaction=False) as pipe:
        for score in scores:
            pipe.set(_verdict_key(source, score.minute), score.verdict.value, ex=VERDICT_TTL)
        pipe.execute()


def get_verdicts(source: Source, start: datetime, end: datetime) -> dict[datetime, Verdict]:
    """The latest verdict of each minute in [start, end) that has one."""
    minutes = minutes_between(start, end)
    if not minutes:
        return {}
    values = redis_client().mget([_verdict_key(source, minute) for minute in minutes])
    return {
        minute: Verdict(value)
        for minute, value in zip(minutes, values, strict=True)
        if value is not None
    }


def _verdict_key(source: Source, minute: datetime) -> str:
    return f"ingest-health:verdict:v1:{source.name}:{int(minute.timestamp()) // 60}"


def minutes_between(start: datetime, end: datetime) -> list[datetime]:
    return [
        start + timedelta(minutes=offset) for offset in range((end - start) // timedelta(minutes=1))
    ]
