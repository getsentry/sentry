from datetime import datetime, timedelta

import pytest

from sentry.ingest_health.counts import ERRORS_STORED, redis_client
from sentry.ingest_health.scoring import Verdict, get_verdicts
from sentry.ingest_health.tasks import score_ingest_health
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.options import override_options

NOW = before_now(days=1).replace(second=0, microsecond=0)
FIRST = NOW - timedelta(minutes=30)
OPTIONS = {
    "ingest_health.scoring.enabled": True,
    "ingest_health.errors_stored.enabled": True,
    "ingest_health.spans_handed_off.enabled": False,
}


def count_key(minute: datetime) -> str:
    return ERRORS_STORED._count_key(int(minute.timestamp()) // 60)


def set_count(minute: datetime, count: int) -> None:
    redis_client().set(count_key(minute), count)


def set_counts(start: datetime, count: int, minutes: int = 40) -> None:
    for offset in range(minutes):
        set_count(start + timedelta(minutes=offset), count)


def score_at(now: datetime) -> dict[datetime, Verdict]:
    with freeze_time(now), override_options(OPTIONS):
        score_ingest_health()
    return get_verdicts(ERRORS_STORED, FIRST, NOW)


@pytest.fixture
def normal_weeks() -> None:
    """100 errors a minute in each past week, and so far this week."""
    for week in range(5):
        set_counts(FIRST - timedelta(minutes=5, weeks=week), 100)


@pytest.mark.usefixtures("normal_weeks")
def test_normal_volume_is_complete() -> None:
    assert set(score_at(NOW).values()) == {Verdict.COMPLETE}


@pytest.mark.usefixtures("normal_weeks")
def test_delayed_minute_completes_when_its_data_arrives() -> None:
    minute = NOW - timedelta(minutes=1)
    set_count(minute, 10)
    assert score_at(NOW)[minute] == Verdict.INCOMPLETE

    set_count(minute, 95)
    assert score_at(NOW + timedelta(minutes=1))[minute] == Verdict.COMPLETE


@pytest.mark.usefixtures("normal_weeks")
def test_first_minute_of_a_full_outage_is_incomplete() -> None:
    minute = NOW - timedelta(minutes=1)
    redis_client().delete(count_key(minute))

    verdicts = score_at(NOW)

    assert verdicts[minute] == Verdict.INCOMPLETE
    assert verdicts[minute - timedelta(minutes=1)] == Verdict.COMPLETE


@pytest.mark.usefixtures("normal_weeks")
def test_one_lost_week_does_not_lower_the_baseline() -> None:
    set_counts(FIRST - timedelta(minutes=5, weeks=1), 0)
    set_counts(FIRST - timedelta(minutes=5), 60)

    assert set(score_at(NOW).values()) == {Verdict.INCOMPLETE}


def test_no_verdict_without_enough_history() -> None:
    set_counts(FIRST - timedelta(minutes=5, weeks=1), 100)

    assert score_at(NOW) == {}


@pytest.mark.usefixtures("normal_weeks")
def test_no_verdict_for_a_source_that_is_turned_off() -> None:
    with (
        freeze_time(NOW),
        override_options({**OPTIONS, "ingest_health.errors_stored.enabled": False}),
    ):
        score_ingest_health()

    assert get_verdicts(ERRORS_STORED, FIRST, NOW) == {}
