"""Read per-minute metrics and top field values from Snuba's errors and spans datasets.

Use ADv2's filters to select the events in the measurement plan. Keep sample
counts and incomplete minutes so comparisons and breakdowns can use the same
readings even when data is still arriving.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import NamedTuple, assert_never

from snuba_sdk import (
    Column,
    Condition,
    Direction,
    Entity,
    Function,
    Granularity,
    Limit,
    Op,
    OrderBy,
    Query,
)

from sentry import features
from sentry.anomaly_detection.contracts import Metric, Minute, as_minute
from sentry.anomaly_detection.inputs.measurements import (
    AGGREGATES,
    ERROR_RELEASE,
    ERROR_USER,
    SeriesQuery,
    Window,
)
from sentry.anomaly_detection.inputs.query import (
    ScopedSpans,
    error_env,
    error_where,
    number,
    run_errors,
    utc,
)
from sentry.api.bases.organization import OrganizationTelemetryPermission
from sentry.api.endpoints.timeseries import INGESTION_DELAY, BucketBoundaries
from sentry.api.helpers.ingestion_delay import get_ingestion_delay_status
from sentry.search.events.builder.discover import UnresolvedQuery
from sentry.search.events.types import QueryBuilderConfig, SnubaParams, SnubaRow, WhereType
from sentry.seer.anomaly_context.incident_windows import ONE_MINUTE, Period
from sentry.seer.anomaly_context.investigation_scope import InvestigationScope
from sentry.seer.anomaly_context.measurement_plan import EventSet
from sentry.snuba.dataset import Dataset
from sentry.snuba.referrer import Referrer
from sentry.snuba.spans_rpc import Spans
from sentry.utils.snuba import get_snuba_column_name

_REFERRER = Referrer.ANOMALY_DETECTION_ENRICH.value
_COUNT = AGGREGATES[Metric.COUNT]
_SAMPLES = AGGREGATES[Metric.COUNT_SAMPLE]
_USERS = AGGREGATES[Metric.COUNT_UNIQUE_USER]
_SAMPLED = {AGGREGATES[Metric.P95_DURATION], AGGREGATES[Metric.FAILURE_RATE]}


class MinuteReading(NamedTuple):
    value: float | None
    samples: float | None
    incomplete: bool = False


type MinuteReadings = dict[Minute, MinuteReading]


class ValueCount(NamedTuple):
    value: str | int | float | None
    events: int


@dataclass
class SnubaMeasurements:
    scope: InvestigationScope
    aggregates: dict[EventSet, set[str]]
    _series: dict[EventSet, dict[str, MinuteReadings] | Exception] = field(
        default_factory=dict, init=False
    )

    def minute_readings(self, query: SeriesQuery) -> MinuteReadings:
        """A series, its denominator and several breakdowns can share one query."""
        events = EventSet.from_series(query)
        if events not in self._series:
            try:
                with self.scope.read(OrganizationTelemetryPermission):
                    self._series[events] = self._timeseries(events)
            except Exception as error:
                self._series[events] = error
        series = self._series[events]
        if isinstance(series, Exception):
            raise series
        return series[query["aggregate"]]

    def top_values(
        self, field: str, query: SeriesQuery, period: Period, rows: int
    ) -> list[ValueCount]:
        """Rank the field's values by the number of matching events in this period."""
        events = EventSet.from_series(query)
        aggregate = query["aggregate"]
        with self.scope.read(OrganizationTelemetryPermission):
            match events.dataset:
                case "errors":
                    column = get_snuba_column_name(field)
                    count = Function("count", [])
                    values = run_errors(
                        self.scope.organization,
                        Query(
                            match=Entity("events"),
                            select=[count],
                            where=self._error_conditions(events, period),
                            groupby=[Column(column)],
                            orderby=[OrderBy(count, Direction.DESC)],
                            limit=Limit(rows),
                        ),
                        _REFERRER,
                    )
                    return [ValueCount(row[column], int(row[_COUNT])) for row in values]
                case "spans":
                    response = Spans.run_table_query(
                        params=SnubaParams(
                            organization=self.scope.organization,
                            projects=[self.scope.project],
                            start=period.start,
                            end=period.end,
                        ),
                        query_string=events.query,
                        selected_columns=[field, aggregate],
                        orderby=[f"-{aggregate}"],
                        offset=0,
                        limit=rows,
                        referrer=_REFERRER,
                        config=self._span_filters(events),
                        sampling_mode="HIGHEST_ACCURACY",
                    )
                    return [ValueCount(row[field], int(row[aggregate])) for row in response["data"]]
                case _:
                    assert_never(events.dataset)

    def _timeseries(self, events: EventSet) -> dict[str, MinuteReadings]:
        axes = self.aggregates[events]
        period = self.scope.windows.timeseries
        window = self._window
        match events.dataset:
            case "errors":
                rows = self._error_minutes(events, axes)
                complete_through = self.scope.windows.now.timestamp() - INGESTION_DELAY
            case "spans":
                result = Spans.run_timeseries_query(
                    params=replace(window.timeseries_params(), end=period.end),
                    query_string=events.query,
                    y_axes=sorted(axes | {_SAMPLES}),
                    referrer=_REFERRER,
                    config=replace(self._span_filters(events), stable_timestamp_quantization=True),
                    sampling_mode="HIGHEST_ACCURACY",
                )
                rows = result.data["data"]
                complete_through = self._spans_complete_through
            case _:
                assert_never(events.dataset)

        boundaries = BucketBoundaries(
            now=self.scope.windows.now.timestamp(),
            query_start=period.start.timestamp(),
            query_end=period.end.timestamp(),
            complete_through=complete_through,
        )
        return self._readings(events, rows, boundaries)

    def _readings(
        self, events: EventSet, rows: list[SnubaRow], boundaries: BucketBoundaries
    ) -> dict[str, MinuteReadings]:
        window = self._window
        points = {}
        for row in rows:
            if window.contains(utc(row["time"])):
                at = window.parse(row["time"])
                if at in points:
                    raise ValueError("Duplicate minute in anomaly series")
                points[at] = row

        axes = self.aggregates[events]
        series: dict[str, MinuteReadings] = {axis: {} for axis in axes}
        selected = axes | {_SAMPLES} if events.dataset == "spans" else axes
        for at in window.buckets():
            incomplete = (
                boundaries.incomplete_reason(at.timestamp(), window.granularity_secs) is not None
            )
            row = points.get(at, {})
            # Only a fully empty bucket means zero traffic. A missing metric stays unknown.
            empty = not row or all(axis in row and row[axis] is None for axis in selected)
            samples = None
            if events.dataset == "spans":
                samples = 0.0 if empty else number(row.get(_SAMPLES))
            for axis in axes:
                value = 0.0 if empty else number(row.get(axis))
                if axis in _SAMPLED and not samples:
                    value = None
                series[axis][at] = MinuteReading(value, samples, incomplete)
        return series

    @cached_property
    def _window(self) -> Window[Minute]:
        period = self.scope.windows.timeseries
        # Include the current partial minute in breakdown totals but not in comparisons.
        end = period.end.replace(second=0, microsecond=0)
        return Window(
            organization=self.scope.organization,
            project=self.scope.project,
            start=as_minute(period.start),
            end=as_minute(end if end == period.end else end + ONE_MINUTE),
            step=ONE_MINUTE,
            bucket=as_minute,
        )

    @cached_property
    def _spans_complete_through(self) -> float:
        if features.has("organizations:measured-ingestion-delay-metadata", self.scope.organization):
            status = get_ingestion_delay_status(Spans, self._window.timeseries_params())
            if status and status.complete_through:
                return status.complete_through.timestamp()
        return self.scope.windows.now.timestamp() - INGESTION_DELAY

    def _span_filters(self, events: EventSet) -> ScopedSpans:
        filters = [("environment", (self.scope.environment,))]
        if events.dimension:
            field, value = events.dimension
            filters.append((field, (value,)))
        return ScopedSpans(filters=tuple(filters))

    def _error_minutes(self, events: EventSet, axes: set[str]) -> list[SnubaRow]:
        window = self._window
        select = [Function("count", [])]
        if _USERS in axes:
            select.append(Function("uniq", [Column(ERROR_USER)], _USERS))
        return run_errors(
            self.scope.organization,
            Query(
                match=Entity("events"),
                select=select,
                where=self._error_conditions(events, self.scope.windows.timeseries),
                groupby=[Column("time")],
                granularity=Granularity(window.granularity_secs),
                limit=Limit(len(window.buckets())),
            ),
            _REFERRER,
        )

    def _error_conditions(self, events: EventSet, period: Period) -> list[WhereType]:
        conditions: list[WhereType] = [
            *error_where(self.scope.project, period.start, period.end),
            Condition(error_env(), Op.EQ, self.scope.environment),
        ]
        if events.query:
            # Resolve only the extra filter. Project, environment and row are always
            # separate conditions, even when the agent's filter contains OR.
            builder = UnresolvedQuery(
                dataset=Dataset.Events,
                params={},
                snuba_params=SnubaParams(
                    organization=self.scope.organization,
                    projects=[self.scope.project],
                    start=period.start,
                    end=period.end,
                ),
                config=QueryBuilderConfig(use_aggregate_conditions=True),
            )
            builder.resolve_time_conditions()
            where, having = builder.resolve_conditions(events.query)
            if having:
                raise ValueError("Anomaly filters must select individual events")
            conditions.extend(where)
        match events.dimension:
            case None:
                pass
            case ("issue.id", issue):
                conditions.append(Condition(Column("group_id"), Op.EQ, int(issue)))
            case ("release", release):
                conditions.append(Condition(Column(ERROR_RELEASE), Op.EQ, release))
            case _:
                raise ValueError("Unsupported error dimension")
        return conditions
