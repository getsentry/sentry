from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sentry.web.frontend.debug.charts.metric_detector_evaluation import ThresholdCondition
from sentry.web.frontend.debug.charts.metric_detector_open_periods import OpenPeriod
from sentry.web.frontend.debug.charts.metric_detector_series import TimeseriesPoint


@dataclass(frozen=True)
class MetricQuery:
    name: str
    aggregate: str
    time_window: int
    dataset: str = "events"
    event_types: Sequence[str] = ("error",)


def build_span_query(name: str, aggregate: str, time_window: int) -> MetricQuery:
    return MetricQuery(
        name=name,
        aggregate=aggregate,
        time_window=time_window,
        dataset="events_analytics_platform",
        event_types=("trace_item_span",),
    )


def build_data_source_payload(detector_id: int, query: MetricQuery) -> dict[str, Any]:
    return {
        "id": str(detector_id),
        "organizationId": "1",
        "type": "snuba_query_subscription",
        "sourceId": str(detector_id),
        "queryObj": {
            "id": str(detector_id),
            "status": 0,
            "subscription": f"1/{detector_id}",
            "snubaQuery": {
                "id": str(detector_id),
                "dataset": query.dataset,
                "query": "",
                "aggregate": query.aggregate,
                "timeWindow": query.time_window,
                "environment": None,
                "eventTypes": list(query.event_types),
            },
        },
    }


def build_threshold_condition_payloads(
    conditions: Sequence[ThresholdCondition],
) -> list[dict[str, Any]]:
    return [
        {
            "type": condition.type,
            "comparison": condition.comparison,
            "conditionResult": condition.priority.value,
        }
        for condition in conditions
    ]


def build_detector_payload(
    detector_id: int,
    query: MetricQuery,
    condition_payloads: Sequence[dict[str, Any]],
    config: dict[str, Any],
) -> dict[str, Any]:
    conditions = [
        {"id": str(detector_id * 10 + index), **condition}
        for index, condition in enumerate(condition_payloads)
    ]

    return {
        "id": str(detector_id),
        "projectId": "1",
        "name": query.name,
        "type": "metric_issue",
        "workflowIds": [],
        "owner": None,
        "createdBy": None,
        "dateCreated": "2026-01-05T17:00:00Z",
        "dateUpdated": "2026-01-05T17:00:00Z",
        "dataSources": [build_data_source_payload(detector_id, query)],
        "conditionGroup": {
            "id": str(detector_id),
            "organizationId": "1",
            "logicType": "any",
            "conditions": conditions,
            "actions": [],
        },
        "config": config,
        "enabled": True,
        "alertRuleId": None,
        "ruleId": None,
        "latestGroup": None,
        "openIssues": 0,
    }


def build_events_chart_data_payload(
    *,
    detector: dict[str, Any],
    aggregate: str,
    points: Sequence[TimeseriesPoint],
    open_periods: Sequence[OpenPeriod],
) -> dict[str, Any]:
    return {
        "detector": detector,
        "timeseriesData": [{"seriesName": aggregate, "data": list(points)}],
        "openPeriods": list(open_periods),
    }


def build_sessions_chart_data_payload(
    *,
    detector: dict[str, Any],
    session_response: dict[str, Any],
    open_periods: Sequence[OpenPeriod],
) -> dict[str, Any]:
    return {
        "detector": detector,
        "sessionResponse": session_response,
        "openPeriods": list(open_periods),
    }
