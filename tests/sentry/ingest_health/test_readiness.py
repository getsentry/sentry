from datetime import timedelta
from unittest import mock

from sentry.ingest_health import span_storage
from sentry.ingest_health.counts import ERRORS_STORED, SPANS_HANDED_OFF, Source, redis_client
from sentry.ingest_health.readiness import get_incomplete_minutes
from sentry.ingest_health.scoring import Score, Verdict, store_verdicts
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.options import override_options

NOW = before_now(days=1).replace(second=0, microsecond=0)
BOTH = (ERRORS_STORED, SPANS_HANDED_OFF)
OPTIONS = {
    "ingest_health.errors_stored.enabled": True,
    "ingest_health.spans_handed_off.enabled": True,
}


def store(source: Source, verdicts: dict[int, Verdict]) -> None:
    """Store a verdict for each minute, keyed by how many minutes ago it began."""
    store_verdicts(
        source,
        [Score(NOW - timedelta(minutes=age), 0, 100, verdict) for age, verdict in verdicts.items()],
    )


def incomplete_ages(*sources: Source, oldest: int, options: dict[str, bool] = OPTIONS) -> list[int]:
    with override_options(options):
        minutes = get_incomplete_minutes(sources, NOW - timedelta(minutes=oldest), NOW)
    return sorted((NOW - minute) // timedelta(minutes=1) for minute in minutes)


def test_minute_missing_data_in_either_source_is_incomplete() -> None:
    store(ERRORS_STORED, {3: Verdict.COMPLETE, 2: Verdict.INCOMPLETE, 1: Verdict.COMPLETE})
    store(SPANS_HANDED_OFF, {3: Verdict.COMPLETE, 2: Verdict.COMPLETE, 1: Verdict.INCOMPLETE})

    assert incomplete_ages(*BOTH, oldest=3) == [1, 2]


def test_nothing_is_incomplete_without_verdicts() -> None:
    assert incomplete_ages(*BOTH, oldest=2) == []


def test_minute_that_filled_up_since_it_was_scored_is_complete() -> None:
    minute = NOW - timedelta(minutes=1)
    for week in range(5):
        for offset in range(5):
            counted = minute - timedelta(weeks=week, minutes=offset)
            key = ERRORS_STORED._count_key(int(counted.timestamp()) // 60)
            redis_client().set(key, 100)
    store(ERRORS_STORED, {1: Verdict.INCOMPLETE})

    assert incomplete_ages(ERRORS_STORED, oldest=1) == []


def test_span_minutes_snuba_has_not_stored_are_incomplete() -> None:
    store(ERRORS_STORED, {3: Verdict.COMPLETE, 2: Verdict.COMPLETE, 1: Verdict.COMPLETE})
    store(SPANS_HANDED_OFF, {3: Verdict.COMPLETE, 2: Verdict.COMPLETE, 1: Verdict.COMPLETE})
    options = {**OPTIONS, "ingest_health.span_storage.enabled": True}
    with override_options(options), mock.patch.object(span_storage, "_last_recorded_minute", 0):
        # Snuba scheduled a metric monitor for 3 minutes ago, so it's stored through 2 minutes ago.
        span_storage.record_result(NOW - timedelta(minutes=3))

    assert incomplete_ages(ERRORS_STORED, oldest=3, options=options) == []
    assert incomplete_ages(SPANS_HANDED_OFF, oldest=3, options=options) == [1, 2]


def test_source_that_is_off_is_ignored() -> None:
    store(ERRORS_STORED, {1: Verdict.INCOMPLETE})

    off = {**OPTIONS, "ingest_health.errors_stored.enabled": False}
    assert incomplete_ages(ERRORS_STORED, oldest=1, options=off) == []


def test_failure_to_read_verdicts_never_marks_a_minute_incomplete() -> None:
    store(ERRORS_STORED, {1: Verdict.INCOMPLETE})

    with mock.patch(
        "sentry.ingest_health.readiness.get_verdicts", side_effect=Exception("redis is down")
    ):
        assert incomplete_ages(ERRORS_STORED, oldest=1) == []
