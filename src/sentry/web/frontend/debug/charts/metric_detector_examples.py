from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, TypedDict

from sentry.seer.anomaly_detection.types import (
    AnomalyDetectionSeasonality,
    AnomalyDetectionSensitivity,
    AnomalyDetectionThresholdType,
    AnomalyThresholdDataPoint,
)
from sentry.workflow_engine.types import DetectorPriorityLevel

FIVE_MINUTES = 300

FIFTEEN_MINUTES = 900

ONE_HOUR = 3600

ONE_WEEK = 604800


class TimeseriesPoint(TypedDict):
    name: int
    value: float


def get_bucket_start_ms(first_bucket_start: datetime, time_window: int, bucket_index: int) -> int:
    bucket_start = first_bucket_start + timedelta(seconds=time_window * bucket_index)

    return int(bucket_start.timestamp() * 1000)


def build_timeseries_points(
    values: Iterable[float], first_bucket_start: datetime, time_window: int
) -> list[TimeseriesPoint]:
    return [
        {"name": get_bucket_start_ms(first_bucket_start, time_window, bucket_index), "value": value}
        for bucket_index, value in enumerate(values)
    ]


def build_anomaly_thresholds(
    points: Iterable[TimeseriesPoint],
    lower_bounds: Iterable[float],
    upper_bounds: Iterable[float],
) -> list[AnomalyThresholdDataPoint]:
    return [
        {
            "external_alert_id": 1,
            "timestamp": point["name"] / 1000,
            "value": point["value"],
            "yhat_lower": lower_bound,
            "yhat_upper": upper_bound,
        }
        for point, lower_bound, upper_bound in zip(points, lower_bounds, upper_bounds)
    ]


def build_detector(
    *,
    name: str,
    snuba_query: dict[str, Any],
    conditions: Sequence[dict[str, Any]],
    config: dict[str, Any],
) -> dict[str, Any]:
    return {
        "id": "1",
        "projectId": "1",
        "name": name,
        "type": "metric_issue",
        "workflowIds": [],
        "owner": None,
        "createdBy": None,
        "dateCreated": "2026-01-05T17:00:00Z",
        "dateUpdated": "2026-01-05T17:00:00Z",
        "dataSources": [
            {
                "id": "1",
                "organizationId": "1",
                "type": "snuba_query_subscription",
                "sourceId": "1",
                "queryObj": {
                    "id": "1",
                    "status": 0,
                    "subscription": "1/1",
                    "snubaQuery": snuba_query,
                },
            }
        ],
        "conditionGroup": {
            "id": "1",
            "organizationId": "1",
            "logicType": "any",
            "conditions": list(conditions),
            "actions": [],
        },
        "config": config,
        "enabled": True,
        "alertRuleId": None,
        "ruleId": None,
        "latestGroup": None,
        "openIssues": 0,
    }


SLOW_SEARCH_FIRST_BUCKET_START = datetime(2026, 11, 9, 14, tzinfo=UTC)

SLOW_SEARCH_P95_VALUES = [
    *[310, 325, 318, 330, 322, 335, 328, 340, 332, 345, 338, 350],
    *[420, 560, 720, 880, 1010, 1150, 1290, 1430, 1580, 1690, 1740, 1760],
    *[1750, 1720, 1660, 1570, 1440, 1290, 1130, 980, 850, 730, 620, 540],
    *[470, 410, 370, 345, 330, 322, 335, 318, 328, 315, 325, 320],
]

STATIC_WARNING_AND_CRITICAL_EXAMPLE: dict[str, Any] = {
    "detector": build_detector(
        name="Slow search queries",
        snuba_query={
            "id": "1",
            "dataset": "events_analytics_platform",
            "query": "",
            "aggregate": "p95(span.duration)",
            "timeWindow": FIVE_MINUTES,
            "environment": None,
            "eventTypes": ["trace_item_span"],
        },
        conditions=[
            {
                "type": "gt",
                "comparison": 800,
                "conditionResult": DetectorPriorityLevel.MEDIUM.value,
            },
            {"type": "gt", "comparison": 1500, "conditionResult": DetectorPriorityLevel.HIGH.value},
            {"type": "lte", "comparison": 500, "conditionResult": DetectorPriorityLevel.OK.value},
        ],
        config={"detectionType": "static"},
    ),
    "timeseriesData": [
        {
            "seriesName": "p95(span.duration)",
            "data": build_timeseries_points(
                SLOW_SEARCH_P95_VALUES, SLOW_SEARCH_FIRST_BUCKET_START, FIVE_MINUTES
            ),
        }
    ],
    "openPeriods": [
        {
            "id": "1",
            "groupId": "1",
            "shortId": "EXAMPLE-1",
            "start": "2026-11-09T15:20:00Z",
            "end": "2026-11-09T17:05:00Z",
            "isOpen": False,
            "activities": [
                {
                    "id": "1",
                    "type": "opened",
                    "value": "medium",
                    "dateCreated": "2026-11-09T15:20:00Z",
                },
                {
                    "id": "2",
                    "type": "status_change",
                    "value": "high",
                    "dateCreated": "2026-11-09T15:45:00Z",
                },
                {
                    "id": "3",
                    "type": "status_change",
                    "value": "medium",
                    "dateCreated": "2026-11-09T16:25:00Z",
                },
                {
                    "id": "4",
                    "type": "closed",
                    "value": None,
                    "dateCreated": "2026-11-09T17:05:00Z",
                },
            ],
        }
    ],
}

CHECKOUT_ERRORS_FIRST_BUCKET_START = datetime(2026, 11, 9, 6, tzinfo=UTC)

CHECKOUT_ERROR_COUNTS = [
    *[20, 22, 19, 23, 21, 24, 22, 25, 23, 26, 24, 27],
    *[25, 28, 34, 43, 55, 64, 71, 78, 86, 95, 106, 118],
    *[126, 131, 129, 122, 111, 97, 88, 80, 73, 67, 61, 56],
    *[48, 39, 32, 28, 25, 23, 24, 22, 23, 21, 22, 20],
]

STATIC_RESOLVE_SAME_AS_WARNING_EXAMPLE: dict[str, Any] = {
    "detector": build_detector(
        name="Checkout errors",
        snuba_query={
            "id": "1",
            "dataset": "events",
            "query": "",
            "aggregate": "count()",
            "timeWindow": FIFTEEN_MINUTES,
            "environment": None,
            "eventTypes": ["error"],
        },
        conditions=[
            {"type": "gt", "comparison": 50, "conditionResult": DetectorPriorityLevel.MEDIUM.value},
            {"type": "gt", "comparison": 100, "conditionResult": DetectorPriorityLevel.HIGH.value},
            {"type": "lte", "comparison": 50, "conditionResult": DetectorPriorityLevel.OK.value},
        ],
        config={"detectionType": "static"},
    ),
    "timeseriesData": [
        {
            "seriesName": "count()",
            "data": build_timeseries_points(
                CHECKOUT_ERROR_COUNTS, CHECKOUT_ERRORS_FIRST_BUCKET_START, FIFTEEN_MINUTES
            ),
        }
    ],
    "openPeriods": [
        {
            "id": "2",
            "groupId": "2",
            "shortId": "EXAMPLE-2",
            "start": "2026-11-09T10:15:00Z",
            "end": "2026-11-09T15:15:00Z",
            "isOpen": False,
            "activities": [
                {
                    "id": "5",
                    "type": "opened",
                    "value": "medium",
                    "dateCreated": "2026-11-09T10:15:00Z",
                },
                {
                    "id": "6",
                    "type": "status_change",
                    "value": "high",
                    "dateCreated": "2026-11-09T11:45:00Z",
                },
                {
                    "id": "7",
                    "type": "status_change",
                    "value": "medium",
                    "dateCreated": "2026-11-09T13:30:00Z",
                },
                {
                    "id": "8",
                    "type": "closed",
                    "value": None,
                    "dateCreated": "2026-11-09T15:15:00Z",
                },
            ],
        }
    ],
}

MCP_TOOL_TRAFFIC_FIRST_BUCKET_START = datetime(2026, 11, 8, tzinfo=UTC)

MCP_TOOL_SPAN_COUNTS = [
    *[30, 26, 27, 24, 27, 26, 30, 34, 35, 41, 45, 47],
    *[52, 52, 55, 54, 55, 52, 49, 50, 43, 41, 37, 31],
    *[29, 28, 24, 26, 26, 29, 31, 33, 36, 42, 44, 50],
    *[53, 55, 54, 57, 56, 53, 95, 150, 200, 218, 212, 204],
]

MCP_TOOL_SPAN_COUNTS_LAST_WEEK = [
    *[29, 27, 26, 25, 26, 27, 29, 33, 36, 40, 44, 48],
    *[51, 53, 54, 55, 54, 53, 51, 48, 44, 40, 36, 32],
    *[28, 27, 25, 26, 25, 28, 30, 32, 37, 41, 43, 49],
    *[52, 54, 55, 56, 55, 52, 50, 47, 45, 41, 35, 33],
]

PERCENT_CHANGE_STILL_OPEN_EXAMPLE: dict[str, Any] = {
    "detector": build_detector(
        name="MCP tool traffic",
        snuba_query={
            "id": "1",
            "dataset": "events_analytics_platform",
            "query": "",
            "aggregate": "count(span.duration)",
            "timeWindow": ONE_HOUR,
            "environment": None,
            "eventTypes": ["trace_item_span"],
        },
        conditions=[
            {"type": "gt", "comparison": 400, "conditionResult": DetectorPriorityLevel.HIGH.value},
            {"type": "lte", "comparison": 300, "conditionResult": DetectorPriorityLevel.OK.value},
        ],
        config={"detectionType": "percent", "comparisonDelta": ONE_WEEK},
    ),
    "timeseriesData": [
        {
            "seriesName": "count(span.duration)",
            "data": build_timeseries_points(
                MCP_TOOL_SPAN_COUNTS, MCP_TOOL_TRAFFIC_FIRST_BUCKET_START, ONE_HOUR
            ),
        }
    ],
    "comparisonTimeseriesData": [
        {
            "seriesName": "count(span.duration)",
            "data": build_timeseries_points(
                MCP_TOOL_SPAN_COUNTS_LAST_WEEK, MCP_TOOL_TRAFFIC_FIRST_BUCKET_START, ONE_HOUR
            ),
        }
    ],
    "openPeriods": [
        {
            "id": "3",
            "groupId": "3",
            "shortId": "EXAMPLE-3",
            "start": "2026-11-09T21:00:00Z",
            "end": None,
            "isOpen": True,
            "activities": [
                {
                    "id": "9",
                    "type": "opened",
                    "value": "high",
                    "dateCreated": "2026-11-09T21:00:00Z",
                },
            ],
        }
    ],
}

API_LATENCY_FIRST_BUCKET_START = datetime(2026, 11, 8, tzinfo=UTC)

API_LATENCY_P95_VALUES = [
    *[186, 187, 178, 183, 179, 186, 192, 193, 205, 207, 221, 222],
    *[234, 233, 242, 238, 241, 233, 228, 229, 214, 212, 199, 197],
    *[191, 182, 183, 178, 183, 182, 191, 197, 200, 212, 216, 228],
    *[229, 238, 237, 243, 236, 238, 252, 281, 318, 349, 362, 358],
]

API_LATENCY_LOWER_BOUNDS = [
    *[157, 152, 149, 148, 149, 152, 157, 163, 170, 178, 186, 193],
    *[199, 204, 207, 208, 207, 204, 199, 193, 186, 178, 170, 163],
    *[159, 154, 150, 149, 151, 153, 159, 164, 172, 179, 188, 194],
    *[201, 205, 209, 209, 208, 206, 200, 195, 187, 180, 171, 165],
]

API_LATENCY_UPPER_BOUNDS = [
    *[221, 216, 213, 212, 213, 216, 221, 227, 234, 242, 250, 257],
    *[263, 268, 271, 272, 271, 268, 263, 257, 250, 242, 234, 227],
    *[223, 218, 214, 213, 215, 217, 223, 228, 236, 243, 252, 258],
    *[265, 269, 273, 273, 272, 270, 264, 259, 251, 244, 235, 229],
]

API_LATENCY_P95_POINTS = build_timeseries_points(
    API_LATENCY_P95_VALUES, API_LATENCY_FIRST_BUCKET_START, ONE_HOUR
)

ANOMALY_STILL_OPEN_EXAMPLE: dict[str, Any] = {
    "detector": build_detector(
        name="API latency",
        snuba_query={
            "id": "1",
            "dataset": "events_analytics_platform",
            "query": "",
            "aggregate": "p95(span.duration)",
            "timeWindow": ONE_HOUR,
            "environment": None,
            "eventTypes": ["trace_item_span"],
        },
        conditions=[
            {
                "type": "anomaly_detection",
                "comparison": {
                    "sensitivity": AnomalyDetectionSensitivity.MEDIUM.value,
                    "seasonality": AnomalyDetectionSeasonality.AUTO.value,
                    "thresholdType": AnomalyDetectionThresholdType.ABOVE.value,
                },
                "conditionResult": DetectorPriorityLevel.HIGH.value,
            }
        ],
        config={"detectionType": "dynamic"},
    ),
    "timeseriesData": [{"seriesName": "p95(span.duration)", "data": API_LATENCY_P95_POINTS}],
    "anomalyThresholds": build_anomaly_thresholds(
        API_LATENCY_P95_POINTS, API_LATENCY_LOWER_BOUNDS, API_LATENCY_UPPER_BOUNDS
    ),
    "openPeriods": [
        {
            "id": "4",
            "groupId": "4",
            "shortId": "EXAMPLE-4",
            "start": "2026-11-09T20:00:00Z",
            "end": None,
            "isOpen": True,
            "activities": [
                {
                    "id": "10",
                    "type": "opened",
                    "value": "high",
                    "dateCreated": "2026-11-09T20:00:00Z",
                },
            ],
        }
    ],
}

METRIC_DETECTOR_EXAMPLES_BY_TITLE = {
    "Static: warning and critical, resolve below warning": STATIC_WARNING_AND_CRITICAL_EXAMPLE,
    "Static: resolve is the same as warning": STATIC_RESOLVE_SAME_AS_WARNING_EXAMPLE,
    "Percent change: 4x last week, still open": PERCENT_CHANGE_STILL_OPEN_EXAMPLE,
    "Anomaly: latency just started rising, still open": ANOMALY_STILL_OPEN_EXAMPLE,
}
