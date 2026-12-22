from datetime import UTC, datetime
from typing import Any

from sentry.web.frontend.debug.charts.anomaly_investigation_example import (
    build_events_stats_points,
)

SIX_HOURS = 6 * 60 * 60

REGRESSION_FIRST_BUCKET_START = datetime(2026, 12, 1, tzinfo=UTC)

REGRESSION_BREAKPOINT = datetime(2026, 12, 11, tzinfo=UTC)

REGRESSION_CHART_END = datetime(2026, 12, 15, tzinfo=UTC)

CHECKOUT_P95_DURATION_MILLISECONDS = [
    *[212, 198, 187, 205, 221, 194, 189, 208],
    *[216, 201, 183, 199, 225, 190, 186, 211],
    *[209, 196, 191, 203, 218, 188, 184, 207],
    *[222, 199, 185, 201, 214, 193, 190, 206],
    *[219, 197, 188, 204, 223, 192, 187, 210],
    *[448, 431, 462, 475, 493, 441, 437, 469],
    *[486, 452, 444, 471, 498, 446, 439, 466],
]

ENDPOINT_REGRESSION_EXAMPLE: dict[str, Any] = {
    "evidenceData": {
        "aggregate_range_1": 203,
        "aggregate_range_2": 461,
        "breakpoint": int(REGRESSION_BREAKPOINT.timestamp()),
    },
    "percentileData": build_events_stats_points(
        CHECKOUT_P95_DURATION_MILLISECONDS, REGRESSION_FIRST_BUCKET_START, SIX_HOURS
    ),
}

SERIALIZE_P95_DURATION_NANOSECONDS = [
    *[12_400_000, 11_900_000, 12_800_000, 12_100_000],
    *[13_200_000, 11_700_000, 12_300_000, 12_600_000],
    *[12_900_000, 12_000_000, 11_600_000, 12_500_000],
    *[13_100_000, 11_800_000, 12_200_000, 12_700_000],
    *[12_300_000, 11_900_000, 12_600_000, 12_100_000],
    *[13_000_000, 11_700_000, 12_400_000, 12_800_000],
    *[13_300_000, 12_000_000, 11_800_000, 12_500_000],
    *[12_900_000, 11_600_000, 12_200_000, 12_700_000],
    *[12_800_000, 12_100_000, 11_900_000, 12_400_000],
    *[13_100_000, 11_800_000, 12_300_000, 12_600_000],
    *[30_200_000, 29_400_000, 31_800_000, 32_500_000],
    *[33_900_000, 29_900_000, 30_600_000, 32_100_000],
    *[33_400_000, 30_800_000, 29_700_000, 31_900_000],
    *[34_200_000, 30_100_000, 29_800_000, 31_500_000],
]

FUNCTION_REGRESSION_EXAMPLE: dict[str, Any] = {
    "evidenceData": {
        "aggregate_range_1": 12.4,
        "aggregate_range_2": 31.4,
        "breakpoint": int(REGRESSION_BREAKPOINT.timestamp()),
    },
    "rawResponse": {
        "data": build_events_stats_points(
            SERIALIZE_P95_DURATION_NANOSECONDS, REGRESSION_FIRST_BUCKET_START, SIX_HOURS
        ),
        "meta": {
            "fields": {"time": "date", "p95": "duration"},
            "units": {"time": None, "p95": "nanosecond"},
        },
        "start": int(REGRESSION_FIRST_BUCKET_START.timestamp()),
        "end": int(REGRESSION_CHART_END.timestamp()),
    },
}
