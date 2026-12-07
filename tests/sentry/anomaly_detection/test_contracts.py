from datetime import UTC, datetime

import pytest

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    Metric,
    SeriesKey,
    SeriesSlice,
    Signal,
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
