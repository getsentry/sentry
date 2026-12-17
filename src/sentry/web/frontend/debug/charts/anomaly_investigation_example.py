from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

ONE_MINUTE = 60

EventsStatsPoint = tuple[int, list[dict[str, float]]]


def get_bucket_start_seconds(
    first_bucket_start: datetime, time_window: int, bucket_index: int
) -> int:
    bucket_start = first_bucket_start + timedelta(seconds=time_window * bucket_index)

    return int(bucket_start.timestamp())


def build_events_stats_points(
    values: Iterable[float], first_bucket_start: datetime, time_window: int
) -> list[EventsStatsPoint]:
    return [
        (
            get_bucket_start_seconds(first_bucket_start, time_window, bucket_index),
            [{"count": value}],
        )
        for bucket_index, value in enumerate(values)
    ]


OUTBOUND_HTTP_FIRST_BUCKET_START = datetime(2026, 11, 9, 17, 50, tzinfo=UTC)

OUTBOUND_HTTP_FAILURE_RATES = [
    *[0, 0, 0.002, 0, 0, 0, 0.001, 0, 0, 0, 0, 0],
    *[0, 0.003, 0.001, 0, 0, 0, 0, 0, 0, 0.002, 0, 0],
    *[0, 0, 0, 0, 0.004, 0.006, 0.003, 0, 0, 0.005, 0.007, 0.002],
    *[0, 0, 0, 0.001, 0, 0, 0, 0, 0, 0, 0, 0],
    *[0, 0, 0, 0, 0.012, 0.096, 0.071, 0.034, 0.018, 0.009, 0.006, 0.004],
    *[0.003, 0.002, 0.005, 0.004, 0.002, 0, 0, 0.003, 0.005, 0.004, 0.002, 0],
    *[0, 0, 0, 0, 0, 0.002, 0.001, 0, 0, 0, 0, 0],
    *[0, 0, 0.001, 0, 0, 0, 0, 0, 0, 0, 0, 0.002],
    *[0, 0, 0, 0, 0, 0, 0.004, 0.008, 0.005, 0.002, 0, 0],
    *[0, 0.003, 0.006, 0.002, 0, 0, 0, 0, 0, 0, 0, 0],
]

ANOMALY_INVESTIGATION_EXAMPLE: dict[str, Any] = {
    "seriesName": "outbound_http · failure_rate · spike · payments.internal:4000",
    "stats": {
        "data": build_events_stats_points(
            OUTBOUND_HTTP_FAILURE_RATES, OUTBOUND_HTTP_FIRST_BUCKET_START, ONE_MINUTE
        )
    },
}
