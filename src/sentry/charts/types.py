from enum import Enum
from typing import TypedDict


class ChartType(Enum):
    """
    This enum defines the chart styles we can render.

    This directly maps to the chartcuterie configuration [0] in the frontend
    code. Be sure to keep these in sync when adding or removing types.

    [0]: app/chartcuterie/config.tsx.
    """

    SLACK_DISCOVER_TOTAL_PERIOD = "slack:discover.totalPeriod"
    SLACK_DISCOVER_TOTAL_DAILY = "slack:discover.totalDaily"
    SLACK_DISCOVER_TOP5_PERIOD = "slack:discover.top5Period"
    SLACK_DISCOVER_TOP5_PERIOD_LINE = "slack:discover.top5PeriodLine"
    SLACK_DISCOVER_TOP5_DAILY = "slack:discover.top5Daily"
    SLACK_DISCOVER_PREVIOUS_PERIOD = "slack:discover.previousPeriod"
    SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_PERIOD = "slack:discover.higherResolutionTotalPeriod"
    SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_DAILY = "slack:discover.higherResolutionTotalDaily"
    SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_PERIOD = "slack:discover.higherResolutionTop5Period"
    SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_PERIOD_LINE = (
        "slack:discover.higherResolutionTop5PeriodLine"
    )
    SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_DAILY = "slack:discover.higherResolutionTop5Daily"
    SLACK_DISCOVER_HIGHER_RESOLUTION_PREVIOUS_PERIOD = (
        "slack:discover.higherResolutionPreviousPeriod"
    )
    SLACK_METRIC_ALERT_EVENTS = "slack:metricAlert.events"
    SLACK_METRIC_ALERT_SESSIONS = "slack:metricAlert.sessions"
    SLACK_PERFORMANCE_ENDPOINT_REGRESSION = "slack:performance.endpointRegression"
    SLACK_PERFORMANCE_FUNCTION_REGRESSION = "slack:performance.functionRegression"
    SLACK_METRIC_DETECTOR_EVENTS = "slack:metricDetector.events"
    SLACK_METRIC_DETECTOR_SESSIONS = "slack:metricDetector.sessions"
    SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS = "slack:metricDetector.higherResolutionEvents"
    SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_SESSIONS = (
        "slack:metricDetector.higherResolutionSessions"
    )
    SLACK_TIMESERIES = "slack:timeseries"
    SLACK_DASHBOARDS_WIDGET = "slack:dashboardsWidget"
    SLACK_HEATMAP = "slack:heatmap"


class ChartSize(TypedDict):
    width: int
    height: int
