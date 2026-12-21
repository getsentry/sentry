from datetime import timedelta

import pytest
from pydantic import ValidationError

from sentry.anomaly_detection.contracts import SeriesSlice, Signal, utc_minute
from sentry.anomaly_detection.streaming.aggregate import ProjectPartial, SeriesMessage, Totals
from sentry.anomaly_detection.streaming.history import HistoryState, PartitionHistory
from sentry.anomaly_detection.streaming.observation import Progress, Source

START = utc_minute(2024, 1, 8, 12)
START_MS = int(START.timestamp()) * 1000
MINUTE_MS = 60_000
CHECKOUT = SeriesSlice(1, "prod", Signal.ENDPOINTS, "/checkout")
ONE, TWO = Totals(1.0, 1, 1.0), Totals(2.0, 2, 0.0)
IDLE = Totals()


def _partial(
    minute: float,
    totals: Totals,
    source_partition: int = 0,
    project_id: int = 1,
    width_ms: int = MINUTE_MS,
) -> SeriesMessage:
    return SeriesMessage(
        partial=ProjectPartial(
            source=Source(topic="obs", partition=source_partition),
            project_id=project_id,
            start=START + timedelta(minutes=minute),
            width_ms=width_ms,
            slices=[(CHECKOUT._replace(project_id=project_id), totals)],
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
    if message.partial is not None:
        history.apply_partial(offset, message.partial)
    elif message.progress is not None:
        history.apply_progress(offset, message.progress)
        while history.complete():
            pass


def _window(history: PartitionHistory, key: SeriesSlice = CHECKOUT) -> list[Totals | None]:
    """Each bucket's totals in the window, oldest first."""
    end_ms, width_ms = history.complete_before_ms, history.width_ms
    if end_ms is None or width_ms is None:
        return []
    starts = range(end_ms - history.window_ms, end_ms, width_ms)
    return [history.totals(key, start, start + width_ms) for start in starts]


def _feed(
    state: HistoryState, messages: list[SeriesMessage], start: int = 0
) -> list[Totals | None]:
    for offset, message in list(enumerate(messages))[start:]:
        _apply(state.partitions[0], offset, message)
    return _window(state.partitions[0])


def test_a_gap_is_no_traffic() -> None:
    messages = [_progress(0), _partial(1, ONE), _progress(4)]

    assert _feed(_state(), messages) == [IDLE, ONE, IDLE, IDLE]


def test_buckets_before_every_source_reported_are_unknown() -> None:
    # Source 1 had already passed minute 2 when it was first heard from, so whether its
    # projects had traffic before then is unknown. Totals that did arrive still count.
    messages = [
        _progress(0, partition=0, partitions=2),
        _partial(1, ONE),
        _progress(2, partition=1, partitions=2),
        _progress(4, partition=0, partitions=2),
        _progress(4, partition=1, partitions=2),
    ]

    assert _feed(_state(), messages) == [None, ONE, IDLE, IDLE]


def test_a_bucket_joins_the_window_once_every_source_is_past_it() -> None:
    state = _state(window_minutes=2)
    messages = [
        _progress(0, partition=0, partitions=2),
        _progress(0, partition=1, partitions=2),
        _partial(0, ONE),
        _partial(1, TWO),
        _progress(2, partition=0, partitions=2),
        _progress(1, partition=1, partitions=2),
    ]
    assert _feed(state, messages) == [None, ONE]

    messages.append(_progress(2, partition=1, partitions=2))
    assert _feed(state, messages, start=6) == [ONE, TWO]


def test_partials_from_different_sources_add_up() -> None:
    messages = [
        _progress(0, partition=0, partitions=2),
        _progress(0, partition=1, partitions=2),
        _partial(0, ONE, source_partition=0),
        _progress(1, partition=0, partitions=2),
        _partial(0, TWO, source_partition=1),
        _progress(1, partition=1, partitions=2),
    ]

    assert _feed(_state(window_minutes=1), messages) == [Totals(3.0, 3, 1.0)]


def test_a_partial_sent_again_replaces_the_first() -> None:
    state = _state(window_minutes=1)
    messages = [_progress(0), _partial(0, ONE), _partial(0, TWO), _progress(1)]
    assert _feed(state, messages) == [TWO]

    # And once its bucket is complete, it changes nothing.
    messages.append(_partial(0, TWO))
    assert _feed(state, messages, start=4) == [TWO]
    assert state.partitions[0].pending == {}


def test_projects_of_one_source_dont_replace_each_other() -> None:
    state = _state(window_minutes=1)
    _feed(state, [_progress(0), _partial(0, ONE), _partial(0, TWO, project_id=2), _progress(1)])

    assert _window(state.partitions[0]) == [ONE]
    assert _window(state.partitions[0], CHECKOUT._replace(project_id=2)) == [TWO]


def test_the_window_slides_and_forgets_idle_slices() -> None:
    state = _state(window_minutes=2)
    messages = [_progress(0), _partial(0, ONE), _partial(1, TWO), _progress(2), _progress(3)]
    assert _feed(state, messages) == [TWO, IDLE]

    messages.append(_progress(4))
    assert _feed(state, messages, start=5) == [IDLE, IDLE]
    assert state.partitions[0].slices == []


def test_sub_minute_buckets_fill_the_same_window() -> None:
    messages = [_progress(0), _partial(0.25, ONE, width_ms=15_000), _progress(1)]
    state = _state(window_minutes=1)

    assert _feed(state, messages) == [IDLE, ONE, IDLE, IDLE]
    assert state.partitions[0].totals(CHECKOUT, START_MS, START_MS + MINUTE_MS) == ONE


def test_a_span_with_an_unknown_bucket_is_unknown() -> None:
    state = _state(window_minutes=2)
    _feed(state, [_progress(0.5), _partial(0.5, ONE, width_ms=30_000), _progress(2)])
    history = state.partitions[0]

    assert history.totals(CHECKOUT, START_MS, START_MS + MINUTE_MS) is None
    assert history.totals(CHECKOUT, START_MS + 30_000, START_MS + MINUTE_MS) == ONE


def test_a_new_bucket_width_starts_history_over() -> None:
    messages = [
        _progress(0),
        _partial(0, ONE),
        _progress(1),
        _partial(1, TWO, width_ms=30_000),
        _progress(2),
    ]

    assert _feed(_state(window_minutes=2), messages) == [None, None, TWO, IDLE]


_MESSAGES = [
    _progress(0),
    _partial(0, ONE),
    _progress(1),
    _partial(1, TWO),
    _partial(1, ONE, source_partition=1),
    _progress(2),
    _progress(3),
    _partial(3, TWO),
    _progress(4),
    _partial(4, ONE),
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
    assert _MESSAGES[low_water] == _partial(1, TWO)

    fresh = HistoryState(window_ms=before.window_ms, source_topics=["obs"])
    fresh.assign({0: low_water})

    assert _feed(fresh, _MESSAGES, start=low_water) == expected


def test_restoring_partitions_from_another_config_fails() -> None:
    with pytest.raises(ValidationError):
        HistoryState.parse_obj({**_state().dict(), "window_ms": MINUTE_MS})


def test_one_progress_message_completes_one_bucket_at_a_time() -> None:
    history = _state(window_minutes=2).partitions[0]
    for offset, message in enumerate([_progress(0), _partial(0, ONE), _partial(2, TWO)]):
        _apply(history, offset, message)
    progress = _progress(3).progress
    assert progress is not None
    history.apply_progress(3, progress)

    seen = []
    while history.complete():
        seen.append(_window(history))

    assert seen == [[None, ONE], [ONE, IDLE], [IDLE, TWO]]
