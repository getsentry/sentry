from datetime import UTC, datetime, timedelta, timezone

import pytest

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    Metric,
    SeriesKey,
    SeriesSlice,
    Signal,
    as_hour,
    as_minute,
    first_minute,
    hour_of,
    is_hour,
    is_minute,
    utc_hour,
    utc_minute,
)

START = datetime(2024, 1, 8, 12, tzinfo=UTC)
KEY = SeriesKey(1, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/checkout")


def test_series_slice_drops_only_the_metric() -> None:
    assert KEY.slice == SeriesSlice(1, "prod", Signal.ENDPOINTS, "/checkout")
    assert KEY.slice.series(Metric.COUNT) == SeriesKey(
        1, "prod", Signal.ENDPOINTS, Metric.COUNT, "/checkout"
    )
    assert KEY.slice.series(KEY.metric) == KEY


def test_episode_replace_returns_a_changed_copy() -> None:
    episode = Episode(KEY, ChangeType.SLOWDOWN, START, actual=900.0, expected=300.0, confidence=0.9)
    closed = episode.replace(ended_at=START, peak_ratio=3.0)

    assert closed is not episode
    assert (closed.ended_at, closed.peak_ratio) == (START, 3.0)
    assert (episode.ended_at, episode.peak_ratio) == (None, 1.0)
    assert (closed.key, closed.start, closed.actual) == (KEY, START, 900.0)

    closed.escalations.append((START, 2.0))
    assert episode.escalations == []


def test_episode_compares_values_and_is_unhashable() -> None:
    episode = Episode(KEY, ChangeType.SLOWDOWN, START, actual=900.0, expected=300.0, confidence=0.9)

    assert episode.replace() == episode
    assert episode.replace(confidence=0.5) != episode
    with pytest.raises(TypeError):
        hash(episode)


def test_bucket_checks_require_utc_boundaries() -> None:
    minute = datetime(2024, 1, 8, 12, 5, tzinfo=UTC)

    assert is_minute(minute) and not is_hour(minute)
    assert is_minute(START) and is_hour(START)
    assert as_minute(minute) == minute
    assert as_hour(START) == START
    assert hour_of(as_minute(minute)) == START
    assert first_minute(as_hour(START)) == START
    for value in (
        minute.replace(second=1),
        minute.replace(microsecond=1),
        minute.replace(tzinfo=None),
        minute.astimezone(timezone(timedelta(hours=1))),
    ):
        assert not is_minute(value)
        with pytest.raises(ValueError):
            as_minute(value)
    with pytest.raises(ValueError):
        as_hour(minute)


def test_bucket_constructors_build_utc_boundaries() -> None:
    assert utc_minute(2024, 1, 8, 12, 5) == datetime(2024, 1, 8, 12, 5, tzinfo=UTC)
    assert utc_hour(2024, 1, 8, 12) == START
    assert is_minute(utc_minute(2024, 1, 8)) and is_hour(utc_hour(2024, 1, 8))
