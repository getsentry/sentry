from datetime import timedelta

import pytest
from pydantic import ValidationError

from sentry.anomaly_detection.contracts import Metric, SeriesKey, Signal, utc_minute
from sentry.anomaly_detection.streaming.aggregate import ProjectBucket, SeriesMessage
from sentry.anomaly_detection.streaming.history import HistoryState, PartitionHistory
from sentry.anomaly_detection.streaming.observation import Progress, Source

START = utc_minute(2024, 1, 8, 12)
START_MS = int(START.timestamp()) * 1000
MINUTE_MS = 60_000
COUNT = SeriesKey(1, "prod", Signal.ENDPOINTS, Metric.COUNT, "/checkout")
RATE = COUNT._replace(metric=Metric.FAILURE_RATE)


def _bucket(
    minute: float, value: float, key: SeriesKey = COUNT, width_ms: int = MINUTE_MS
) -> SeriesMessage:
    start = START + timedelta(minutes=minute)
    return SeriesMessage(
        bucket=ProjectBucket(
            project_id=key.project_id, start=start, width_ms=width_ms, values=[(key, value)]
        )
    )


def _progress(minute: float, partition: int = 0, partitions: int = 1) -> SeriesMessage:
    """Progress through the start of `minute`."""
    return SeriesMessage(
        progress=Progress(
            source=Source(topic="obs", partition=partition),
            through_ms=START_MS + int(minute * MINUTE_MS),
            source_partitions=partitions,
        )
    )


def _state(window_minutes: int = 4) -> HistoryState:
    state = HistoryState(window_ms=window_minutes * MINUTE_MS, source_topics=["obs"])
    state.assign({0: 0})
    return state


def _apply(history: PartitionHistory, offset: int, message: SeriesMessage) -> None:
    if message.bucket is not None:
        history.apply_bucket(offset, message.bucket)
    elif message.progress is not None:
        history.apply_progress(offset, message.progress)
        while history.complete():
            pass


def _feed(
    state: HistoryState, messages: list[SeriesMessage], start: int = 0
) -> dict[SeriesKey, list[float | None]]:
    for offset, message in list(enumerate(messages))[start:]:
        _apply(state.partitions[0], offset, message)
    return {window.key: window.values for window in state.partitions[0].windows()}


def test_gaps_are_zero_for_counts_and_missing_for_rates() -> None:
    messages = [_progress(0), _bucket(1, 5.0), _bucket(1, 0.5, RATE), _progress(4)]

    assert _feed(_state(), messages) == {
        COUNT: [0.0, 5.0, 0.0, 0.0],
        RATE: [None, 0.5, None, None],
    }


def test_buckets_before_every_source_reported_are_unknown() -> None:
    # Source 1 had already passed minute 2 when it was first heard from, so whether its
    # projects had traffic before then is unknown. A value that did arrive still counts.
    messages = [
        _progress(0, partition=0, partitions=2),
        _bucket(1, 5.0),
        _progress(2, partition=1, partitions=2),
        _progress(4, partition=0, partitions=2),
        _progress(4, partition=1, partitions=2),
    ]

    assert _feed(_state(), messages) == {COUNT: [None, 5.0, 0.0, 0.0]}


def test_a_bucket_joins_the_window_once_every_source_is_past_it() -> None:
    state = _state(window_minutes=2)
    messages = [
        _progress(0, partition=0, partitions=2),
        _progress(0, partition=1, partitions=2),
        _bucket(0, 1.0),
        _bucket(1, 2.0),
        _progress(2, partition=0, partitions=2),
        _progress(1, partition=1, partitions=2),
    ]
    assert _feed(state, messages) == {COUNT: [None, 1.0]}

    messages.append(_progress(2, partition=1, partitions=2))
    assert _feed(state, messages, start=6) == {COUNT: [1.0, 2.0]}


def test_windows_slide_and_forget_idle_series() -> None:
    state = _state(window_minutes=2)
    messages = [_progress(0), _bucket(0, 1.0), _bucket(1, 2.0), _progress(2), _progress(3)]
    assert _feed(state, messages) == {COUNT: [2.0, 0.0]}

    messages.append(_progress(4))
    assert _feed(state, messages, start=5) == {}
    assert state.partitions[0].series == []


def test_a_resent_bucket_overwrites() -> None:
    messages = [_progress(0), _bucket(0, 1.0), _bucket(0, 1.0), _progress(1)]

    assert _feed(_state(window_minutes=1), messages) == {COUNT: [1.0]}


def test_sub_minute_buckets_fill_the_same_window() -> None:
    messages = [_progress(0), _bucket(0.25, 3.0, width_ms=15_000), _progress(1)]

    assert _feed(_state(window_minutes=1), messages) == {COUNT: [0.0, 3.0, 0.0, 0.0]}


def test_a_new_bucket_width_starts_history_over() -> None:
    messages = [
        _progress(0),
        _bucket(0, 1.0),
        _progress(1),
        _bucket(1, 2.0, width_ms=30_000),
        _progress(2),
    ]

    assert _feed(_state(window_minutes=2), messages) == {COUNT: [None, None, 2.0, 0.0]}


_MESSAGES = [
    _progress(0),
    _bucket(0, 1.0),
    _progress(1),
    _bucket(1, 2.0),
    _bucket(1, 0.5, RATE),
    _progress(2),
    _progress(3),
    _bucket(3, 4.0),
    _progress(4),
    _bucket(4, 5.0),
    _progress(5),
]


@pytest.mark.parametrize("stop", [1, 4, 8, 10])
def test_restoring_a_dump_and_replaying_matches_an_uninterrupted_run(stop: int) -> None:
    uninterrupted = _state()
    expected = _feed(uninterrupted, _MESSAGES)

    before = _state()
    _feed(before, _MESSAGES[:stop])
    restored = HistoryState.parse_raw(before.json())
    assert restored == before

    resumed = _feed(restored, _MESSAGES, start=restored.partitions[0].low_water())
    assert resumed == expected
    assert restored == uninterrupted


def test_replaying_from_low_water_without_a_dump_rebuilds_the_values() -> None:
    before = _state()
    expected = _feed(before, _MESSAGES)
    low_water = before.partitions[0].low_water()
    assert _MESSAGES[low_water] == _bucket(1, 2.0)

    fresh = HistoryState(window_ms=before.window_ms, source_topics=["obs"])
    fresh.assign({0: low_water})

    assert _feed(fresh, _MESSAGES, start=low_water) == expected


def test_restoring_partitions_from_another_config_fails() -> None:
    with pytest.raises(ValidationError):
        HistoryState.parse_obj({**_state().dict(), "window_ms": MINUTE_MS})


def test_one_progress_message_completes_one_bucket_at_a_time() -> None:
    history = _state(window_minutes=2).partitions[0]
    for offset, message in enumerate([_progress(0), _bucket(0, 1.0), _bucket(2, 3.0)]):
        _apply(history, offset, message)
    progress = _progress(3).progress
    assert progress is not None
    history.apply_progress(3, progress)

    seen = []
    while history.complete():
        seen.append([window.values for window in history.windows()])

    assert seen == [[[None, 1.0]], [[1.0, 0.0]], [[0.0, 3.0]]]
