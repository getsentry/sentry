"""Read per-minute metrics and top field values from Snuba's errors and spans datasets."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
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
    Or,
    OrderBy,
    Query,
)

from sentry import features
from sentry.anomaly_detection.contracts import Metric, Minute, as_minute
from sentry.anomaly_detection.inputs.measurements import (
    AGGREGATES,
    ERROR_RELEASE,
    ERROR_USER,
    InventoryDataset,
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

# Snuba returns at most this many rows.
_MAX_ROWS = 10_000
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
type FieldValue = str | int | float | None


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
    ) -> list[FieldValue]:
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
                    return [row[column] for row in values]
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
                    return [row[field] for row in response["data"]]
                case _:
                    assert_never(events.dataset)

    def value_minutes(
        self, field: str, query: SeriesQuery, values: list[FieldValue]
    ) -> dict[FieldValue, MinuteReadings]:
        """The full time series of each of these values of the field."""
        if not values:
            return {}
        events = EventSet.from_series(query)
        aggregate = query["aggregate"]
        rows: dict[FieldValue, list[SnubaRow]] = {value: [] for value in values}
        with self.scope.read(OrganizationTelemetryPermission):
            match events.dataset:
                case "errors":
                    column = get_snuba_column_name(field)
                    for row in self._error_minutes(events, {aggregate}, column, values):
                        rows[row[column]].append(row)
                case "spans":
                    results = Spans.run_top_events_timeseries_query(
                        params=self._spans_params,
                        query_string=events.query,
                        y_axes=[aggregate, _SAMPLES],
                        raw_groupby=[field],
                        orderby=None,
                        limit=len(values),
                        include_other=False,
                        referrer=_REFERRER,
                        config=replace(
                            self._span_filters(events), stable_timestamp_quantization=True
                        ),
                        sampling_mode="HIGHEST_ACCURACY",
                        top_events={
                            "data": [{field: value} for value in values],
                            "meta": {"fields": {}},
                            "confidence": [],
                        },
                    )
                    for result in results.values():
                        rows[values[result.data["order"]]] = result.data["data"]
                case _:
                    assert_never(events.dataset)
            return {
                value: self._readings(events.dataset, {aggregate}, minutes)[aggregate]
                for value, minutes in rows.items()
            }

    def _timeseries(self, events: EventSet) -> dict[str, MinuteReadings]:
        axes = self.aggregates[events]
        match events.dataset:
            case "errors":
                rows = self._error_minutes(events, axes)
            case "spans":
                result = Spans.run_timeseries_query(
                    params=self._spans_params,
                    query_string=events.query,
                    y_axes=sorted(axes | {_SAMPLES}),
                    referrer=_REFERRER,
                    config=replace(self._span_filters(events), stable_timestamp_quantization=True),
                    sampling_mode="HIGHEST_ACCURACY",
                )
                rows = result.data["data"]
            case _:
                assert_never(events.dataset)
        return self._readings(events.dataset, axes, rows)

    def _readings(
        self, dataset: InventoryDataset, axes: set[str], rows: list[SnubaRow]
    ) -> dict[str, MinuteReadings]:
        window = self._window
        period = self.scope.windows.timeseries
        boundaries = BucketBoundaries(
            now=self.scope.windows.now.timestamp(),
            query_start=period.start.timestamp(),
            query_end=period.end.timestamp(),
            complete_through=(
                self._spans_complete_through
                if dataset == "spans"
                else self.scope.windows.now.timestamp() - INGESTION_DELAY
            ),
        )
        points = {}
        for row in rows:
            if window.contains(utc(row["time"])):
                at = window.parse(row["time"])
                if at in points:
                    raise ValueError("Duplicate minute in anomaly series")
                points[at] = row

        series: dict[str, MinuteReadings] = {axis: {} for axis in axes}
        selected = axes | {_SAMPLES} if dataset == "spans" else axes
        for at in window.buckets():
            incomplete = (
                boundaries.incomplete_reason(at.timestamp(), window.granularity_secs) is not None
            )
            row = points.get(at, {})
            # Only a fully empty bucket means zero traffic. A missing metric stays unknown.
            empty = not row or all(axis in row and row[axis] is None for axis in selected)
            samples = None
            if dataset == "spans":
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
    def _spans_params(self) -> SnubaParams:
        return replace(self._window.timeseries_params(), end=self.scope.windows.timeseries.end)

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

    def _error_minutes(
        self,
        events: EventSet,
        axes: set[str],
        column: str | None = None,
        values: Sequence[FieldValue] = (),
    ) -> list[SnubaRow]:
        """Count errors per minute, split by these values of the column if there is one."""
        window = self._window
        select = [Function("count", [])]
        if _USERS in axes:
            select.append(Function("uniq", [Column(ERROR_USER)], _USERS))
        groupby = [Column("time")]
        split: list[WhereType] = []
        if column:
            groupby.append(Column(column))
            split.append(_matches_any(Column(column), values))
        # Read long incidents in parts, so the row limit never cuts off minutes.
        step = _MAX_ROWS // max(1, len(values)) * ONE_MINUTE
        rows: list[SnubaRow] = []
        start: datetime = window.start
        end = self.scope.windows.timeseries.end
        while start < end:
            period = Period(start, min(start + step, end))
            rows += run_errors(
                self.scope.organization,
                Query(
                    match=Entity("events"),
                    select=select,
                    where=[*self._error_conditions(events, period), *split],
                    groupby=groupby,
                    granularity=Granularity(window.granularity_secs),
                    limit=Limit(_MAX_ROWS),
                ),
                _REFERRER,
            )
            start = period.end
        return rows

    def _error_conditions(self, events: EventSet, period: Period) -> list[WhereType]:
        conditions: list[WhereType] = [
            *error_where(self.scope.project, period.start, period.end),
            Condition(error_env(), Op.EQ, self.scope.environment),
        ]
        if events.query:
            # Keep scope conditions outside the filter so OR cannot widen the query.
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


def _matches_any(column: Column, values: Sequence[FieldValue]) -> Condition | Or:
    conditions: list[Condition] = []
    if present := [value for value in values if value is not None]:
        conditions.append(Condition(column, Op.IN, present))
    if None in values:
        conditions.append(Condition(Function("isNull", [column]), Op.EQ, 1))
    return Or(conditions) if len(conditions) > 1 else conditions[0]
