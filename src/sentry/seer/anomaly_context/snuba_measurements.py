"""Read per-minute metrics and top field values from Snuba's errors and spans datasets."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import cached_property
from typing import TYPE_CHECKING, NamedTuple, assert_never

from sentry_protos.snuba.v1.trace_item_filter_pb2 import NotFilter, TraceItemFilter

from sentry import features
from sentry.anomaly_detection.contracts import Metric, Minute, as_minute
from sentry.anomaly_detection.inputs.measurements import (
    AGGREGATES,
    InventoryDataset,
    SeriesQuery,
    Window,
)
from sentry.anomaly_detection.inputs.query import (
    ScopedSpans,
    number,
    span_attribute_filter,
    utc,
)
from sentry.api.bases.organization import OrganizationTelemetryPermission
from sentry.api.endpoints.timeseries import INGESTION_DELAY, BucketBoundaries
from sentry.api.event_search import SearchFilter, SearchKey, SearchValue
from sentry.api.helpers.ingestion_delay import get_ingestion_delay_status
from sentry.search.eap.rpc_utils import and_trace_item_filters
from sentry.search.events.builder.errors import (
    ErrorsQueryBuilder,
    ErrorsTimeseriesQueryBuilder,
    ErrorsTopEventsQueryBuilder,
)
from sentry.search.events.types import QueryBuilderConfig, SnubaParams, SnubaRow
from sentry.seer.anomaly_context.context_queries import FAILURE_COUNT, EventSet, ExcludedValue
from sentry.seer.anomaly_context.incident_windows import ONE_MINUTE, Period
from sentry.seer.anomaly_context.investigation_scope import InvestigationScope
from sentry.snuba.dataset import Dataset
from sentry.snuba.errors import PARSER_CONFIG_OVERRIDES
from sentry.snuba.referrer import Referrer
from sentry.snuba.spans_rpc import Spans

if TYPE_CHECKING:
    from sentry.search.eap.resolver import SearchResolver

# Snuba returns at most this many rows.
_MAX_ROWS = 10_000
_REFERRER = Referrer.ANOMALY_DETECTION_ENRICH.value
_SAMPLES = AGGREGATES[Metric.COUNT_SAMPLE]
# The spans that failure_count() counts.
_FAILURES = "has:span.status !span.status:[ok,cancelled,unknown]"
_SAMPLED = {AGGREGATES[Metric.P95_DURATION], AGGREGATES[Metric.FAILURE_RATE]}


@dataclass(frozen=True, kw_only=True)
class _SpansWithout(ScopedSpans):
    """Spans that also leave out one value of a field, matched literally."""

    without: tuple[str, str] | None = None

    def extra_conditions(
        self,
        search_resolver: SearchResolver,
        selected_columns: list[str] | None,
        equations: list[str] | None,
    ) -> TraceItemFilter | None:
        scoped = super().extra_conditions(search_resolver, selected_columns, equations)
        if self.without is None:
            return scoped
        field, value = self.without
        source = span_attribute_filter(search_resolver, field, (value,))
        if source is None:
            raise ValueError("Excluded value has no filter")
        return and_trace_item_filters(
            scoped, TraceItemFilter(not_filter=NotFilter(filters=[source]))
        )


class MinuteReading(NamedTuple):
    value: float | None  # None when there is nothing to measure, like a p95 without requests.
    samples: float | None  # How many stored events the value comes from.


# Leaves out minutes that haven't ended, or whose last events may still arrive.
type MinuteReadings = dict[Minute, MinuteReading]
type FieldValue = str | int | float | None


@dataclass
class SnubaMeasurements:
    scope: InvestigationScope
    aggregates: dict[EventSet, set[str]]
    _series: dict[EventSet, dict[str, MinuteReadings] | Exception] = field(
        default_factory=dict, init=False
    )

    def minute_readings(
        self, query: SeriesQuery, without: ExcludedValue | None = None
    ) -> MinuteReadings:
        """A series, its denominator and several breakdowns can share one query."""
        events = EventSet.from_series(query)
        if without:
            events = events._replace(without=(without["field"], without["value"]))
            self.aggregates[events] = {query["aggregate"]}
        if events not in self._series:
            try:
                self.scope.require(OrganizationTelemetryPermission)
                self._series[events] = self._timeseries(events)
            except Exception as error:
                self._series[events] = error
        series = self._series[events]
        if isinstance(series, Exception):
            raise series
        return series[query["aggregate"]]

    def error_count(self, query: SeriesQuery, period: Period) -> int:
        """Run the series' count once over the whole period, without grouping by minute."""
        self.scope.require(OrganizationTelemetryPermission)
        events = EventSet.from_series(query)
        aggregate = query["aggregate"]
        [row] = self._run_errors(
            events,
            ErrorsQueryBuilder(
                Dataset.Events,
                {},
                snuba_params=self._error_params(period),
                query=events.query,
                selected_columns=[aggregate],
                config=_errors_config(),
            ),
        )
        return int(row[aggregate])

    def top_value_minutes(
        self, field: str, query: SeriesQuery, limit: int
    ) -> dict[FieldValue, MinuteReadings]:
        """The full time series of the field's most common values during the incident."""
        events = EventSet.from_series(query)
        aggregate = query["aggregate"]
        self.scope.require(OrganizationTelemetryPermission)
        # Rank over complete minutes, so an unfinished one can't change the top values.
        incident = self.scope.windows.incident
        complete_through = datetime.fromtimestamp(self._complete_through(events.dataset), UTC)
        end = min(incident.end, complete_through).replace(second=0, microsecond=0)
        if end <= incident.start:
            return {}
        ranking = Period(incident.start, end)
        match events.dataset:
            case "errors":
                rows = self._top_error_minutes(events, field, aggregate, limit, ranking)
            case "spans":
                rows = self._top_span_minutes(events, field, aggregate, limit, ranking)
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
            now=period.end.timestamp(),
            query_start=period.start.timestamp(),
            query_end=period.end.timestamp(),
            complete_through=self._complete_through(dataset),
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
            if boundaries.incomplete_reason(at.timestamp(), window.granularity_secs) is not None:
                continue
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
                series[axis][at] = MinuteReading(value, samples)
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
        return self.scope.windows.incident.end.timestamp() - INGESTION_DELAY

    def _complete_through(self, dataset: InventoryDataset) -> float:
        if dataset == "spans":
            return self._spans_complete_through
        return self.scope.windows.incident.end.timestamp() - INGESTION_DELAY

    def _span_filters(self, events: EventSet) -> ScopedSpans:
        filters = [("environment", (self.scope.environment,))]
        if events.dimension:
            field, value = events.dimension
            filters.append((field, (value,)))
        return _SpansWithout(filters=tuple(filters), without=events.without)

    def _top_span_minutes(
        self, events: EventSet, field: str, aggregate: str, limit: int, ranking: Period
    ) -> dict[FieldValue, list[SnubaRow]]:
        query = events.query
        if aggregate == FAILURE_COUNT:
            # Without this, the samples would include successful requests.
            query = f"({query}) {_FAILURES}" if query else _FAILURES
        top = Spans.run_table_query(
            params=replace(
                self._spans_params, start=ranking.start, end=ranking.end, granularity_secs=None
            ),
            query_string=query,
            selected_columns=[field, aggregate],
            orderby=[f"-{aggregate}"],
            offset=0,
            limit=limit,
            referrer=_REFERRER,
            config=self._span_filters(events),
            sampling_mode="HIGHEST_ACCURACY",
        )
        results = Spans.run_top_events_timeseries_query(
            params=self._spans_params,
            query_string=query,
            y_axes=[aggregate, _SAMPLES],
            raw_groupby=[field],
            orderby=None,
            limit=limit,
            include_other=False,
            referrer=_REFERRER,
            config=replace(self._span_filters(events), stable_timestamp_quantization=True),
            sampling_mode="HIGHEST_ACCURACY",
            top_events=top,
        )
        return {
            top["data"][result.data["order"]][field]: result.data["data"]
            for result in results.values()
        }

    def _error_minutes(self, events: EventSet, axes: set[str]) -> list[SnubaRow]:
        rows = []
        for part in self._error_periods():
            series = ErrorsTimeseriesQueryBuilder(
                Dataset.Events,
                {},
                interval=self._window.granularity_secs,
                snuba_params=self._error_params(part),
                query=events.query,
                selected_columns=sorted(axes),
                config=_errors_config(),
                limit=_MAX_ROWS,
            )
            rows.extend(self._run_errors(events, series))
        return rows

    def _error_periods(self, rows_per_minute: int = 1) -> Iterator[Period]:
        """Split long incidents into parts, so the row limit never cuts off minutes."""
        step = _MAX_ROWS // rows_per_minute * ONE_MINUTE
        start, end = self.scope.windows.timeseries.start, self.scope.windows.timeseries.end
        while start < end:
            part = Period(start, min(start + step, end))
            yield part
            start = part.end

    def _top_error_minutes(
        self, events: EventSet, field: str, aggregate: str, limit: int, ranking: Period
    ) -> dict[FieldValue, list[SnubaRow]]:
        ranked = ErrorsQueryBuilder(
            Dataset.Events,
            {},
            snuba_params=self._error_params(ranking),
            query=events.query,
            selected_columns=[field, aggregate],
            orderby=[f"-{aggregate}"],
            limit=limit,
            config=_errors_config(),
        )
        top = self._run_errors(events, ranked)
        # Tags come back under a prefixed name, which the top events builder expects.
        column = ranked.tag_to_prefixed_map.get(field, field)
        minutes: dict[FieldValue, list[SnubaRow]] = {row[column]: [] for row in top}
        if not top:
            return minutes
        for part in self._error_periods(len(top)):
            series = ErrorsTopEventsQueryBuilder(
                Dataset.Events,
                {},
                interval=self._window.granularity_secs,
                top_events=top,
                snuba_params=self._error_params(part),
                query=events.query,
                selected_columns=[field],
                timeseries_columns=[aggregate],
                config=_errors_config(),
                limit=_MAX_ROWS,
            )
            for row in self._run_errors(events, series):
                minutes[row[column]].append(row)
        return minutes

    def _run_errors(
        self,
        events: EventSet,
        builder: ErrorsQueryBuilder | ErrorsTimeseriesQueryBuilder | ErrorsTopEventsQueryBuilder,
    ) -> list[SnubaRow]:
        if events.dimension:
            # A raw value is matched literally. A search query would read "*" in it as a wildcard.
            field, value = events.dimension
            row = builder.default_filter_converter(
                SearchFilter(
                    SearchKey(field),
                    "=",
                    SearchValue(int(value) if field == "issue.id" else value, use_raw_value=True),
                )
            )
            if row is None:
                # Without the filter the series would cover every row.
                raise ValueError("Anomaly row has no filter")
            builder.where.append(row)
        if events.without:
            # A raw value is matched literally. A search query would read "*" in it as a wildcard.
            field, value = events.without
            others = builder.default_filter_converter(
                SearchFilter(SearchKey(field), "!=", SearchValue(value, use_raw_value=True))
            )
            if others is None:
                # Without the filter the series would still include the value.
                raise ValueError("Excluded value has no filter")
            builder.where.append(others)
        return builder.process_results(builder.run_query(_REFERRER))["data"]

    def _error_params(self, period: Period) -> SnubaParams:
        environment = self.scope.environment_object if self.scope.environment else None
        return SnubaParams(
            organization=self.scope.organization,
            projects=[self.scope.project],
            environments=[environment],
            start=period.start,
            end=period.end,
        )


def _errors_config() -> QueryBuilderConfig:
    return QueryBuilderConfig(
        parser_config_overrides=PARSER_CONFIG_OVERRIDES,
        transform_alias_to_input_format=True,
        skip_tag_resolution=True,
    )
