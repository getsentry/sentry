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

OUTBOUND_HTTP_INCIDENT_START = datetime(2026, 11, 9, 18, 42, tzinfo=UTC)

OUTBOUND_HTTP_CHART_END = datetime(2026, 11, 9, 19, 50, tzinfo=UTC)

ANOMALY_INVESTIGATION_INCIDENT_WINDOW_EXAMPLE: dict[str, Any] = {
    **ANOMALY_INVESTIGATION_EXAMPLE,
    "anomalyPeriod": {
        "start": int(OUTBOUND_HTTP_INCIDENT_START.timestamp()),
        "end": int(OUTBOUND_HTTP_CHART_END.timestamp()),
    },
}

CHECKOUT_FIRST_BUCKET_START = datetime(2026, 11, 9, 17, 50, tzinfo=UTC)

CHECKOUT_ANOMALY_START = datetime(2026, 11, 9, 18, 30, tzinfo=UTC)

CHECKOUT_ANOMALY_END = datetime(2026, 11, 9, 19, 15, tzinfo=UTC)

CHECKOUT_P95_DURATIONS = [
    *[204, 198, 211, 195, 202, 219, 207, 193, 201, 214, 199, 206],
    *[210, 197, 203, 221, 208, 194, 200, 212, 205, 196, 209, 215],
    *[201, 207, 192, 218, 204, 199, 213, 206, 198, 211, 203, 208],
    *[197, 205, 214, 200, 290, 520, 810, 960, 1010, 985, 1040, 1002],
    *[978, 1021, 995, 1033, 1008, 986, 1015, 997, 1042, 1011, 989, 1024],
    *[1003, 976, 1018, 1036, 992, 1009, 1027, 984, 1013, 998, 1031, 1006],
    *[990, 1019, 1004, 1028, 983, 1012, 996, 1022, 1007, 964, 780, 510],
    *[300, 226, 209, 198, 213, 204, 196, 207, 219, 201, 210, 195],
    *[206, 199, 214, 203, 208, 197, 212, 200, 205, 216, 194, 209],
    *[202, 211, 198, 207, 220, 204, 196, 213, 201, 208, 199, 205],
]

ANOMALY_PERIOD_INSIDE_CHART_EXAMPLE: dict[str, Any] = {
    "seriesName": "endpoints · p95 · slowdown · GET /checkout",
    "stats": {
        "data": build_events_stats_points(
            CHECKOUT_P95_DURATIONS, CHECKOUT_FIRST_BUCKET_START, ONE_MINUTE
        )
    },
    "anomalyPeriod": {
        "start": int(CHECKOUT_ANOMALY_START.timestamp()),
        "end": int(CHECKOUT_ANOMALY_END.timestamp()),
    },
}
