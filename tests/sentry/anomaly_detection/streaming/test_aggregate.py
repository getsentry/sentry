from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from sentry.anomaly_detection.contracts import Metric, SeriesKey, SeriesRow, Signal, utc_minute
from sentry.anomaly_detection.streaming.aggregate import (
    AggregatorState,
    PartitionState,
    ProjectBucket,
    bucket_width_ms,
    by_project_bucket,
)
from sentry.anomaly_detection.streaming.observation import Kind, Observation

START = utc_minute(2024, 1, 8, 12)
START_MS = int(START.timestamp()) * 1000
LATENESS = timedelta(seconds=90)


def _at(seconds: float) -> int:
    return START_MS + int(seconds * 1000)


def _error(seconds: float, release: str | None = None) -> Observation:
    return Observation(
        project_id=1,
        env="prod",
        timestamp_ms=_at(seconds),
        received_ms=_at(seconds),
        id="e",
        kind=Kind.ERROR,
        dim="",
        weight=1.0,
        release=release,
    )


def _segment(seconds: float, status: int = 200, weight: float = 2.0) -> Observation:
    return Observation(
        project_id=1,
        env="prod",
        timestamp_ms=_at(seconds),
        received_ms=_at(seconds),
        id="s",
        kind=Kind.SEGMENT,
        dim="/checkout",
        weight=weight,
        http_status=status,
        failed_status=status >= 500,
    )


def _row(
    start: datetime, signal: Signal, metric: Metric, value: float | None, dim: str = ""
) -> SeriesRow[datetime]:
    return SeriesRow(start, SeriesKey(1, "prod", signal, metric, dim), value)


def test_closes_a_bucket_once_the_watermark_passes_its_lateness() -> None:
    state = PartitionState()
    state.apply(0, _at(10), [_error(5, release="1.0"), _segment(6), _segment(7, status=503)])

    assert state.close(LATENESS) == []

    state.apply(1, _at(60 + 90), [])
    rows = state.close(LATENESS)

    assert rows == [
        _row(START, Signal.ENDPOINTS, Metric.COUNT, 4.0, dim="/checkout"),
        _row(START, Signal.ENDPOINTS, Metric.COUNT_SAMPLE, 2.0, dim="/checkout"),
        _row(START, Signal.ENDPOINTS, Metric.FAILURE_RATE, 0.5, dim="/checkout"),
        _row(START, Signal.ERRORS, Metric.COUNT, 1.0),
        _row(START, Signal.ERRORS_BY_RELEASE, Metric.COUNT, 1.0, dim="1.0"),
        _row(START, Signal.FAILED_REQUESTS, Metric.COUNT, 2.0),
        _row(START, Signal.FAILED_REQUESTS, Metric.COUNT_SAMPLE, 1.0),
        _row(START, Signal.REQUESTS, Metric.COUNT, 4.0),
        _row(START, Signal.REQUESTS, Metric.COUNT_SAMPLE, 2.0),
    ]
    assert state.open == []


def test_drops_observations_for_closed_buckets() -> None:
    state = PartitionState()
    state.apply(0, _at(60 + 90), [_error(5)])
    state.close(LATENESS)

    state.apply(1, _at(60 + 91), [_error(10), _error(70)])

    assert state.late == 1
    assert [b.start for b in state.open] == [START + timedelta(minutes=1)]


def test_skips_offsets_already_applied() -> None:
    state = PartitionState(next_offset=5)

    assert not state.apply(4, _at(10), [_error(5)])
    assert state.apply(5, _at(10), [_error(5)])
    assert not state.apply(5, _at(10), [_error(5)])
    assert [p.count for p in state.open[0].partials] == [1.0]


def test_low_water_is_the_earliest_offset_feeding_an_open_bucket() -> None:
    state = PartitionState(next_offset=3)
    assert state.low_water() == 3

    state.apply(3, _at(10), [_error(5)])
    state.apply(4, _at(70), [_error(65)])
    state.apply(5, _at(71), [_error(6)])
    assert state.low_water() == 3

    state.apply(6, _at(60 + 90), [])
    state.close(LATENESS)
    assert state.low_water() == 4


@pytest.mark.parametrize("stop_after", [0, 2, 4])
def test_restoring_a_dump_and_replaying_loses_and_repeats_nothing(stop_after: int) -> None:
    messages = [
        (0, _at(10), [_error(5, release="1.0"), _segment(6)]),
        (1, _at(70), [_segment(65, status=500)]),
        (2, _at(150), [_error(8)]),
        # The error is for minute 0, which closed after offset 2.
        (3, _at(160), [_segment(140), _error(10)]),
        (4, _at(300), [_error(250)]),
        (5, _at(500), []),
    ]

    def run(state: AggregatorState, start: int, stop: int) -> list[SeriesRow[datetime]]:
        rows: list[SeriesRow[datetime]] = []
        for offset, timestamp_ms, observations in messages[start:stop]:
            state.partitions[0].apply(offset, timestamp_ms, observations)
            rows += state.partitions[0].close(LATENESS)
        return rows

    uninterrupted = AggregatorState()
    uninterrupted.assign({0: 0})
    expected = run(uninterrupted, 0, len(messages))

    before = AggregatorState()
    before.assign({0: 0})
    rows = run(before, 0, stop_after + 1)
    restored = AggregatorState.parse_raw(before.json())
    assert restored == before

    # Resume from the committed low-water offset, which replays what's already applied.
    restored.assign({0: 0})
    rows += run(restored, restored.partitions[0].low_water(), len(messages))

    assert rows == expected
    assert restored.partitions[0].late == uninterrupted.partitions[0].late == 1


def test_assign_keeps_retained_partitions_and_starts_new_ones_at_their_offset() -> None:
    state = AggregatorState()
    state.assign({0: 0, 1: 0})
    state.partitions[0].apply(0, _at(10), [_error(5)])

    state.assign({0: 0, 2: 40})

    assert list(state.partitions) == [0, 2]
    assert state.partitions[0].next_offset == 1
    assert state.partitions[2] == PartitionState(next_offset=40)


def test_project_buckets_group_rows_and_round_trip() -> None:
    rows: list[SeriesRow[datetime]] = [
        _row(START, Signal.ERRORS, Metric.COUNT, 1.0),
        _row(START, Signal.ENDPOINTS, Metric.FAILURE_RATE, None, dim="/checkout"),
        SeriesRow(START, SeriesKey(2, "", Signal.ERRORS, Metric.COUNT), 3.0),
    ]

    project_buckets = by_project_bucket(rows, 60_000)

    assert [(b.project_id, b.start) for b in project_buckets] == [(1, START), (2, START)]
    restored = [ProjectBucket.parse_raw(b.json()) for b in project_buckets]
    assert [row for b in restored for row in b.rows()] == rows
    assert {b.width_ms for b in restored} == {60_000}


def test_sub_minute_buckets() -> None:
    state = PartitionState(width_ms=bucket_width_ms(4))
    state.apply(0, _at(25), [_error(5), _error(20), _error(22)])

    state.apply(1, _at(30 + 90), [])

    assert state.close(LATENESS) == [
        _row(START, Signal.ERRORS, Metric.COUNT, 1.0),
        _row(START + timedelta(seconds=15), Signal.ERRORS, Metric.COUNT, 2.0),
    ]


def test_fresh_state_treats_buckets_before_its_first_as_closed() -> None:
    state = PartitionState(next_offset=7)

    state.apply(7, _at(130), [_error(125)])
    state.apply(8, _at(131), [_error(10), _error(126)])

    assert state.late == 1
    assert [p.count for p in state.open[0].partials] == [2.0]


def test_drops_observations_far_in_the_future() -> None:
    state = PartitionState()

    state.apply(0, _at(10), [_error(10 + 6 * 60), _error(10 + 4 * 60)])

    assert state.early == 1
    assert [b.start for b in state.open] == [START + timedelta(minutes=4)]


def test_bucket_width_must_split_a_minute() -> None:
    assert bucket_width_ms(1) == 60_000
    assert bucket_width_ms(8) == 7_500
    with pytest.raises(ValueError):
        bucket_width_ms(7)


def test_restoring_under_another_bucket_width_fails() -> None:
    state = AggregatorState()
    state.assign({0: 0})
    dumped = state.json().replace(
        '"width_ms": 60000, "partitions"', '"width_ms": 15000, "partitions"'
    )

    with pytest.raises(ValidationError):
        AggregatorState.parse_raw(dumped)
