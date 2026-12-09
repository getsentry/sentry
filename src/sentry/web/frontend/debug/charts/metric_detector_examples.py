from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar

from sentry.charts.types import ChartType
from sentry.web.frontend.debug.charts.metric_detector_evaluation import (
    ThresholdCondition,
    evaluate_threshold_priorities,
)
from sentry.web.frontend.debug.charts.metric_detector_open_periods import (
    OpenPeriodIdentity,
    build_open_periods,
)
from sentry.web.frontend.debug.charts.metric_detector_payloads import (
    MetricQuery,
    build_detector_payload,
    build_events_chart_data_payload,
    build_sessions_chart_data_payload,
    build_span_query,
    build_threshold_condition_payloads,
)
from sentry.web.frontend.debug.charts.metric_detector_series import (
    Bump,
    SeriesShape,
    build_series_values,
    build_timeseries_points,
    get_bucket_starts_ms,
)
from sentry.workflow_engine.types import DetectorPriorityLevel

CHART_END = datetime(2026, 11, 9, 18, 0, tzinfo=UTC)

FIVE_MINUTES = 300

FIFTEEN_MINUTES = 900

ONE_HOUR = 3600


@dataclass(frozen=True)
class EvaluatedSeries:
    values: Sequence[float]
    priorities: Sequence[DetectorPriorityLevel]


@dataclass(frozen=True)
class MetricDetectorExample:
    key: str
    title: str
    chart_type: ChartType
    chart_data: dict[str, Any]


@dataclass(frozen=True)
class StaticExample:
    kind: ClassVar[str] = "static"

    title: str
    query: MetricQuery
    conditions: Sequence[ThresholdCondition]
    shape: SeriesShape

    def evaluate(self) -> EvaluatedSeries:
        values = build_series_values(self.shape, self.query.time_window)

        priorities = evaluate_threshold_priorities(self.conditions, values)

        return EvaluatedSeries(values=values, priorities=priorities)

    def build_condition_payloads(self) -> list[dict[str, Any]]:
        return build_threshold_condition_payloads(self.conditions)

    def build_config(self) -> dict[str, Any]:
        return {"detectionType": "static"}


STATIC_EXAMPLES = [
    StaticExample(
        title="Static: warning and critical, resolve below warning",
        query=build_span_query("Slow search queries", "p95(span.duration)", FIVE_MINUTES),
        conditions=[
            ThresholdCondition("gt", 800, DetectorPriorityLevel.MEDIUM),
            ThresholdCondition("gt", 1500, DetectorPriorityLevel.HIGH),
            ThresholdCondition("lte", 500, DetectorPriorityLevel.OK),
        ],
        shape=SeriesShape(
            point_count=150,
            level=320,
            daily_swing=60,
            noise=25,
            decimals=1,
            seed=11,
            bumps=[
                Bump(start=70, length=34, height=650, ramp=6),
                Bump(start=80, length=12, height=900, ramp=3),
            ],
        ),
    ),
    StaticExample(
        title="Static: resolve is the same as warning",
        query=MetricQuery(name="Checkout errors", aggregate="count()", time_window=FIFTEEN_MINUTES),
        conditions=[
            ThresholdCondition("gt", 50, DetectorPriorityLevel.MEDIUM),
            ThresholdCondition("gt", 100, DetectorPriorityLevel.HIGH),
            ThresholdCondition("lte", 50, DetectorPriorityLevel.OK),
        ],
        shape=SeriesShape(
            point_count=150,
            level=22,
            daily_swing=8,
            noise=4,
            seed=12,
            bumps=[
                Bump(start=95, length=40, height=48, ramp=3),
                Bump(start=110, length=14, height=60, ramp=3),
            ],
        ),
    ),
    StaticExample(
        title="Static: critical only, resolve far below critical",
        query=MetricQuery(name="Snuba errors", aggregate="count()", time_window=FIVE_MINUTES),
        conditions=[
            ThresholdCondition("gt", 60, DetectorPriorityLevel.HIGH),
            ThresholdCondition("lte", 20, DetectorPriorityLevel.OK),
        ],
        shape=SeriesShape(
            point_count=150,
            level=9,
            daily_swing=3,
            noise=3,
            seed=13,
            bumps=[
                Bump(start=60, length=14, height=80, ramp=2),
                Bump(start=60, length=65, height=28, ramp=3),
            ],
        ),
    ),
    StaticExample(
        title="Static: very flappy, resolve is the same as critical",
        query=build_span_query("Discover failure rate", "failure_rate()", FIVE_MINUTES),
        conditions=[
            ThresholdCondition("gt", 0.05, DetectorPriorityLevel.HIGH),
            ThresholdCondition("lte", 0.05, DetectorPriorityLevel.OK),
        ],
        shape=SeriesShape(
            point_count=150,
            level=0.041,
            daily_swing=0.003,
            noise=0.006,
            decimals=4,
            seed=14,
            bumps=[Bump(start=55, length=50, height=0.006, ramp=8)],
        ),
    ),
    StaticExample(
        title="Static: traffic drops below warning and critical",
        query=build_span_query("Transactions dropping", "count(span.duration)", FIVE_MINUTES),
        conditions=[
            ThresholdCondition("lt", 100, DetectorPriorityLevel.MEDIUM),
            ThresholdCondition("lt", 5, DetectorPriorityLevel.HIGH),
            ThresholdCondition("gte", 100, DetectorPriorityLevel.OK),
        ],
        shape=SeriesShape(
            point_count=150,
            level=420,
            daily_swing=120,
            noise=25,
            seed=15,
            bumps=[
                Bump(start=85, length=30, scale=0.15, ramp=3),
                Bump(start=92, length=14, scale=0, ramp=1),
            ],
        ),
    ),
]

CRASH_FREE_DETECTOR_ID = 2_820_000

CRASH_FREE_QUERY = MetricQuery(
    name="Crash free session rate",
    aggregate="percentage(sessions_crashed, sessions) AS _crash_rate_alert_aggregate",
    time_window=ONE_HOUR,
    dataset="metrics",
    event_types=(),
)

CRASH_FREE_CONDITIONS = [
    ThresholdCondition("lt", 97, DetectorPriorityLevel.MEDIUM),
    ThresholdCondition("lt", 95, DetectorPriorityLevel.HIGH),
    ThresholdCondition("gte", 97, DetectorPriorityLevel.OK),
]


def build_open_period_identity(example_number: int) -> OpenPeriodIdentity:
    return OpenPeriodIdentity(
        first_open_period_id=612_400_000 + example_number * 100,
        group_id=str(7_012_345_600 + example_number),
        short_id=f"EXAMPLE-{example_number}",
    )


def build_metric_detector_example(
    example: StaticExample, example_number: int
) -> MetricDetectorExample:
    evaluated_series = example.evaluate()

    time_window = example.query.time_window

    bucket_starts_ms = get_bucket_starts_ms(CHART_END, len(evaluated_series.values), time_window)

    detector = build_detector_payload(
        detector_id=2_810_000 + example_number,
        query=example.query,
        condition_payloads=example.build_condition_payloads(),
        config=example.build_config(),
    )

    open_periods = build_open_periods(
        evaluated_series.priorities,
        bucket_starts_ms,
        time_window,
        build_open_period_identity(example_number),
    )

    chart_data = build_events_chart_data_payload(
        detector=detector,
        aggregate=example.query.aggregate,
        points=build_timeseries_points(evaluated_series.values, bucket_starts_ms),
        open_periods=open_periods,
    )

    return MetricDetectorExample(
        key=f"{example.kind}-{example_number}",
        title=example.title,
        chart_type=ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS,
        chart_data=chart_data,
    )


def build_metric_detector_examples() -> list[MetricDetectorExample]:
    return [
        build_metric_detector_example(example, example_number)
        for example_number, example in enumerate(STATIC_EXAMPLES, start=1)
    ]


def build_crash_free_metric_detector_example(
    session_response: dict[str, Any],
) -> MetricDetectorExample:
    detector = build_detector_payload(
        detector_id=CRASH_FREE_DETECTOR_ID,
        query=CRASH_FREE_QUERY,
        condition_payloads=build_threshold_condition_payloads(CRASH_FREE_CONDITIONS),
        config={"detectionType": "static"},
    )

    chart_data = build_sessions_chart_data_payload(
        detector=detector,
        session_response=session_response,
        open_periods=[],
    )

    return MetricDetectorExample(
        key="crash-free",
        title="Crash free sessions: rate stays above warning and critical",
        chart_type=ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_SESSIONS,
        chart_data=chart_data,
    )
