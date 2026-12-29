from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from datetime import datetime, timedelta
from functools import reduce
from typing import Any, Literal, NotRequired, TypedDict

from django.utils import timezone
from rest_framework import status

from sentry import features
from sentry.api.base import logger
from sentry.api.client import ApiError, client
from sentry.api.utils import get_datetime_from_stats_period
from sentry.charts import backend as charts
from sentry.charts.types import ChartSize, ChartType
from sentry.discover.arithmetic import is_equation
from sentry.incidents.logic import translate_aggregate_field
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.typings.metric_detector import AlertContext, OpenPeriodContext
from sentry.models.apikey import ApiKey
from sentry.models.organization import Organization
from sentry.search.utils import parse_datetime_string
from sentry.seer.anomaly_detection.get_anomaly_data import get_anomaly_threshold_data_from_seer
from sentry.seer.anomaly_detection.types import AnomalyThresholdDataPoint
from sentry.snuba.dataset import Dataset
from sentry.snuba.entity_subscription import apply_dataset_query_conditions
from sentry.snuba.models import QuerySubscription, SnubaQuery, SnubaQueryEventType
from sentry.snuba.referrer import Referrer
from sentry.snuba.utils import build_query_strings
from sentry.users.models.user import User
from sentry.users.services.user import RpcUser
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    get_viewer_context,
    viewer_context_scope,
)
from sentry.workflow_engine.endpoints.serializers.detector_serializer import (
    DetectorSerializerResponse,
)

CRASH_FREE_SESSIONS = "percentage(sessions_crashed, sessions) AS _crash_rate_alert_aggregate"
CRASH_FREE_USERS = "percentage(users_crashed, users) AS _crash_rate_alert_aggregate"
SESSION_AGGREGATE_TO_FIELD = {
    CRASH_FREE_SESSIONS: "sum(session)",
    CRASH_FREE_USERS: "count_unique(user)",
}


HIGHER_RESOLUTION_CHART_TYPES = {
    ChartType.SLACK_METRIC_DETECTOR_EVENTS: ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS,
    ChartType.SLACK_METRIC_DETECTOR_SESSIONS: ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_SESSIONS,
}

API_INTERVAL_POINTS_LIMIT = 10000
API_INTERVAL_POINTS_MIN = 150
TIME_FORMAT = "%Y-%m-%dT%H:%M:%S"

ANOMALY_THRESHOLDS_TIMEOUT_SECONDS = 1
ANOMALY_THRESHOLDS_RETRIES = 0


class EventsStatsCount(TypedDict):
    count: float | None
    comparisonCount: NotRequired[float | None]


EventsStatsCountKey = Literal["count", "comparisonCount"]

EventsStatsPoint = tuple[int, Sequence[EventsStatsCount]]


class TimeseriesPoint(TypedDict):
    name: int
    value: float


class Timeseries(TypedDict):
    seriesName: str
    data: list[TimeseriesPoint]


class EventsTimeseriesChartData(TypedDict):
    timeseriesData: list[Timeseries]
    comparisonTimeseriesData: NotRequired[list[Timeseries]]


def incident_date_range(
    alert_time_window: int, date_started: datetime, date_closed: datetime | None
) -> Mapping[str, str]:
    """
    Retrieve the start/end for graphing an incident.
    Will show at least 150 and no more than 10,000 data points.
    This function should match what is in the frontend.
    """
    time_window_milliseconds = alert_time_window * 1000
    min_range = time_window_milliseconds * API_INTERVAL_POINTS_MIN
    max_range = time_window_milliseconds * API_INTERVAL_POINTS_LIMIT
    now = timezone.now()
    start_date: datetime = date_started
    end_date: datetime = date_closed if date_closed else now
    incident_range = max(
        (end_date - start_date).total_seconds() * 1000, 3 * time_window_milliseconds
    )
    range = min(max_range, max(min_range, incident_range))
    half_range = timedelta(milliseconds=range / 2)
    return {
        "start": (start_date - half_range).strftime(TIME_FORMAT),
        "end": min((end_date + half_range), now).strftime(TIME_FORMAT),
    }


def fetch_metric_alert_sessions_data(
    organization: Organization,
    rule_aggregate: str,
    query_params: Mapping[str, str],
    user: User | RpcUser | None = None,
) -> Any:
    try:
        resp = client.get(
            auth=ApiKey(organization_id=organization.id, scope_list=["org:read"]),
            user=user,
            path=f"/organizations/{organization.slug}/sessions/",
            params={
                "field": SESSION_AGGREGATE_TO_FIELD[rule_aggregate],
                "groupBy": "session.status",
                **query_params,
            },
        )
        return resp.data
    except Exception as exc:
        logger.exception(
            "Failed to load sessions for chart: %s",
            exc,
        )
        raise


def build_events_timeseries(
    series_name: str, points: Sequence[EventsStatsPoint], count_key: EventsStatsCountKey
) -> Timeseries:
    return {
        "seriesName": series_name,
        "data": [
            {
                "name": timestamp * 1000,
                "value": reduce(
                    lambda total, count: total + float(count[count_key] or 0),
                    counts,
                    0.0,
                ),
            }
            for timestamp, counts in points
        ],
    }


def fetch_events_stats_points(
    organization: Organization,
    rule_aggregate: str,
    query_params: Mapping[str, str],
    user: User | RpcUser | None = None,
) -> Sequence[EventsStatsPoint]:
    resp = client.get(
        auth=ApiKey(organization_id=organization.id, scope_list=["org:read"]),
        user=user,
        path=f"/organizations/{organization.slug}/events-stats/",
        params={
            "yAxis": rule_aggregate,
            "referrer": Referrer.API_ALERTS_CHARTCUTERIE.value,
            **query_params,
        },
    )

    return resp.data["data"]


def fetch_metric_alert_events_timeseries(
    organization: Organization,
    rule_aggregate: str,
    query_params: Mapping[str, str],
    user: User | RpcUser | None = None,
) -> EventsTimeseriesChartData:
    try:
        points = fetch_events_stats_points(organization, rule_aggregate, query_params, user)

        return {"timeseriesData": [build_events_timeseries(rule_aggregate, points, "count")]}
    except Exception as exc:
        logger.error(
            "Failed to load events-stats for chart: %s",
            exc,
            exc_info=True,
        )
        raise


def fetch_metric_alert_events_timeseries_with_comparison(
    organization: Organization,
    rule_aggregate: str,
    query_params: Mapping[str, str],
    comparison_delta: int,
    user: User | RpcUser | None = None,
) -> EventsTimeseriesChartData:
    comparison_query_params = {**query_params, "comparisonDelta": str(comparison_delta)}

    try:
        points = fetch_events_stats_points(
            organization, rule_aggregate, comparison_query_params, user
        )
    except ApiError as error:
        if error.status_code != status.HTTP_400_BAD_REQUEST:
            raise

        logger.warning(
            "Events-stats rejected the comparison for chart, retrying without it: %s",
            error,
        )

        return fetch_metric_alert_events_timeseries(
            organization, rule_aggregate, query_params, user
        )

    return {
        "timeseriesData": [build_events_timeseries(rule_aggregate, points, "count")],
        "comparisonTimeseriesData": [
            build_events_timeseries(rule_aggregate, points, "comparisonCount")
        ],
    }


def fetch_metric_issue_open_periods(
    organization: Organization,
    open_period_identifier: int,
    time_period: Mapping[str, str],
    user: User | RpcUser | None = None,
    time_window: int = 0,
) -> list[Any]:
    detector_id = open_period_identifier
    try:
        resp = client.get(
            auth=ApiKey(organization_id=organization.id, scope_list=["org:read"]),
            user=user,
            path=f"/organizations/{organization.slug}/open-periods/",
            params={
                "detectorId": detector_id,
                "bucketSize": time_window,
                **time_period,
            },
        )

        return resp.data
    except Exception as exc:
        logger.error(
            "Failed to load incidents for chart: %s",
            exc,
            exc_info=True,
        )
        return []


def parse_chart_time(chart_time: str) -> float:
    return parse_datetime_string(chart_time).timestamp()


def fetch_anomaly_thresholds(
    subscription: QuerySubscription, time_period: Mapping[str, str]
) -> list[AnomalyThresholdDataPoint]:
    try:
        # It is possible we already have a context here so only set to SYSTEM
        # if the viewer context is explicitly None
        scope: AbstractContextManager[None] = nullcontext()

        if get_viewer_context() is None:
            scope = viewer_context_scope(
                ViewerContext(
                    actor=Actor(type=ActorType.SYSTEM),
                    organization_id=subscription.project.organization_id,
                    project_id=subscription.project_id,
                )
            )

        with scope:
            anomaly_thresholds = get_anomaly_threshold_data_from_seer(
                subscription=subscription,
                start=parse_chart_time(time_period["start"]),
                end=parse_chart_time(time_period["end"]),
                timeout=ANOMALY_THRESHOLDS_TIMEOUT_SECONDS,
                retries=ANOMALY_THRESHOLDS_RETRIES,
            )
    except Exception:
        logger.exception(
            "Failed to load anomaly thresholds for chart",
            extra={"subscription_id": subscription.id},
        )

        return []

    return anomaly_thresholds or []


def build_metric_alert_chart(
    organization: Organization,
    snuba_query: SnubaQuery,
    alert_context: AlertContext,
    open_period_context: OpenPeriodContext | None = None,
    period: str | None = None,
    start: str | None = None,
    end: str | None = None,
    user: User | RpcUser | None = None,
    size: ChartSize | None = None,
    subscription: QuerySubscription | None = None,
    detector_serialized_response: DetectorSerializerResponse | None = None,
) -> str | None:
    """
    Builds the dataset required for metric alert chart the same way the frontend would
    """
    dataset = Dataset(snuba_query.dataset)
    query_type = SnubaQuery.Type(snuba_query.type)
    is_crash_free_alert = query_type == SnubaQuery.Type.CRASH_RATE

    style = (
        ChartType.SLACK_METRIC_DETECTOR_SESSIONS
        if is_crash_free_alert
        else ChartType.SLACK_METRIC_DETECTOR_EVENTS
    )

    has_higher_resolution_chart = features.has(
        "organizations:higher-resolution-metric-monitor-chart", organization
    )

    if has_higher_resolution_chart:
        style = HIGHER_RESOLUTION_CHART_TYPES[style]

    if open_period_context:
        time_period = incident_date_range(
            snuba_query.time_window,
            open_period_context.date_started,
            open_period_context.date_closed,
        )
    elif start and end:
        time_period = {"start": start, "end": end}
    else:
        period_start = get_datetime_from_stats_period(period if period else "10000m")
        time_period = {
            "start": period_start.strftime(TIME_FORMAT),
            "end": timezone.now().strftime(TIME_FORMAT),
        }

    chart_data_detector = {
        "detector": detector_serialized_response,
        "openPeriods": fetch_metric_issue_open_periods(
            organization,
            alert_context.action_identifier_id,
            time_period,
            user,
            snuba_query.time_window,
        ),
    }

    # translate_aggregate_field can't resolve equations. Only trace metric and span
    # queries accept them, and the validator never translates those aggregates.
    aggregate = (
        snuba_query.aggregate
        if is_equation(snuba_query.aggregate)
        else translate_aggregate_field(
            snuba_query.aggregate,
            reverse=True,
            allow_eap=dataset == Dataset.EventsAnalyticsPlatform,
        )
    )
    # If we allow alerts to be across multiple orgs this will break
    # TODO: determine whether this validation is necessary
    first_subscription_or_none = snuba_query.subscriptions.first()
    if first_subscription_or_none is None:
        return None

    chart_subscription = subscription or first_subscription_or_none

    project_id = chart_subscription.project_id
    time_window_minutes = snuba_query.time_window // 60
    env_params = {"environment": snuba_query.environment.name} if snuba_query.environment else {}
    query_str = build_query_strings(subscription=subscription, snuba_query=snuba_query).query_string
    query = (
        query_str
        if is_crash_free_alert or dataset == Dataset.EventsAnalyticsPlatform
        else apply_dataset_query_conditions(
            SnubaQuery.Type(snuba_query.type),
            query_str,
            snuba_query.event_types,
            discover=True,
        )
    )

    chart_data = {}
    query_params = {
        **env_params,
        **time_period,
        "project": str(project_id),
        "interval": f"{time_window_minutes}m",
        "query": query,
    }
    if is_crash_free_alert:
        chart_data["sessionResponse"] = fetch_metric_alert_sessions_data(
            organization,
            aggregate,
            query_params,
            user,
        )
    else:
        if query_type == SnubaQuery.Type.PERFORMANCE and dataset == Dataset.PerformanceMetrics:
            query_params["dataset"] = "transactions"
        elif (
            query_type == SnubaQuery.Type.PERFORMANCE
            and dataset == Dataset.EventsAnalyticsPlatform
            and snuba_query.event_types == [SnubaQueryEventType.EventType.TRACE_ITEM_LOG]
        ):
            query_params["dataset"] = "logs"
        elif (
            query_type == SnubaQuery.Type.PERFORMANCE
            and dataset == Dataset.EventsAnalyticsPlatform
            and snuba_query.event_types == [SnubaQueryEventType.EventType.TRACE_ITEM_METRIC]
        ):
            query_params["dataset"] = "tracemetrics"
        elif (
            query_type == SnubaQuery.Type.PERFORMANCE
            and dataset == Dataset.EventsAnalyticsPlatform
            and snuba_query.event_types == [SnubaQueryEventType.EventType.TRACE_ITEM_ENRICHMENT]
        ):
            query_params["dataset"] = "enrichment_attributes"
        elif (
            query_type == SnubaQuery.Type.PERFORMANCE and dataset == Dataset.EventsAnalyticsPlatform
        ):
            query_params["dataset"] = "spans"
        elif query_type == SnubaQuery.Type.ERROR:
            query_params["dataset"] = "errors"
        else:
            query_params["dataset"] = "discover"

        if (
            has_higher_resolution_chart
            and alert_context.detection_type == AlertRuleDetectionType.PERCENT
            and alert_context.comparison_delta
        ):
            chart_data.update(
                fetch_metric_alert_events_timeseries_with_comparison(
                    organization,
                    aggregate,
                    query_params,
                    alert_context.comparison_delta,
                    user,
                )
            )
        else:
            chart_data.update(
                fetch_metric_alert_events_timeseries(
                    organization,
                    aggregate,
                    query_params,
                    user,
                )
            )

    if (
        has_higher_resolution_chart
        and alert_context.detection_type == AlertRuleDetectionType.DYNAMIC
    ):
        chart_data["anomalyThresholds"] = fetch_anomaly_thresholds(chart_subscription, time_period)

    try:
        chart_data.update(chart_data_detector)
        return charts.generate_chart(style, chart_data, size=size)
    except RuntimeError as exc:
        logger.error(
            "Failed to generate chart for metric alert: %s",
            exc,
            exc_info=True,
        )
        return None
