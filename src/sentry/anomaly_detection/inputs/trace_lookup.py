"""Build the trace footprint of an episode (see `correlation.footprint`).

Two steps:

1. Sample up to 20 traces from the series and time of the episode. For an error
   episode these are the most recent errors that have a trace; otherwise the slowest
   spans.
2. Summarize those traces in one batch of queries over every project of the lookup:
   the places they went, and the calls between services.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from snuba_sdk import Column, Condition, Direction, Entity, Limit, Op, OrderBy, Query

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    Metric,
    SeriesKey,
    Service,
    Signal,
)
from sentry.anomaly_detection.correlation.footprint import (
    FOOTPRINT_DEFERRED,
    CallEdge,
    FootprintResult,
    ServiceSlice,
    SliceStats,
    TraceFootprint,
)
from sentry.anomaly_detection.inputs.measurements import (
    AI_SLICES,
    ERROR_RELEASE,
    FAILED_QUERY,
    REQUEST_QUERY,
    REQUESTS,
    SPAN_SLICES,
    SpanSignal,
)
from sentry.anomaly_detection.inputs.query import (
    ScopedSpans,
    error_env,
    error_where,
    number,
    project_map,
    run_errors,
    utc,
)
from sentry.search.events.types import SnubaParams, SnubaRow
from sentry.snuba.referrer import Referrer
from sentry.snuba.rpc_dataset_common import TableQuery
from sentry.snuba.spans_rpc import Spans

if TYPE_CHECKING:
    from sentry.models.organization import Organization
    from sentry.models.project import Project
    from sentry.search.eap.resolver import SearchResolver

_REFERRER = Referrer.ANOMALY_DETECTION_ENRICH.value
_ERROR_TRACE_COLUMN = "contexts[trace.trace_id]"
_TRACE_ID = re.compile(r"[0-9a-f]{32}", re.IGNORECASE)
# The columns that say which service a span row belongs to.
_SERVICE_COLUMNS = ["project.id", "environment"]
_SLICE_AGGREGATES = ["count_unique(trace)", "p95(span.duration)", "count_sample()"]

# How many traces to sample per episode.
_TRACE_SAMPLE_SIZE = 20
# Row limits of the summary queries. Rows past a limit are dropped without an error.
_MAX_SLICE_ROWS = 100  # Per query; the slices the most traces went through are kept.
_MAX_CALL_ROWS = 300  # For HTTP client spans, and again for transactions.
# How many episodes one `TraceLookup` queries for. After that it answers
# FOOTPRINT_DEFERRED.
_MAX_LOOKUPS = 32

_MINUTE = timedelta(minutes=1)
# Sampling normally stops when the episode was detected, but no sooner than 3 and no
# later than 15 minutes after it started.
_MIN_SAMPLED_AFTER_ONSET = timedelta(minutes=3)
_MAX_SAMPLED_AFTER_ONSET = timedelta(minutes=15)
# A new issue is sampled from the 15 minutes before it was detected instead.
_NEW_ISSUE_LOOKBACK = timedelta(minutes=15)

# Traffic that dropped or stopped left no traces to sample.
_UNTRACEABLE_CHANGES = frozenset({ChangeType.DROP, ChangeType.SILENCE})
# Episodes on these signals are sampled from errors; all others from spans.
_ERROR_SIGNALS = frozenset(
    {Signal.ERRORS, Signal.ERROR_RATE, Signal.ERRORS_BY_RELEASE, Signal.NEW_ISSUE}
)
_SLICED_SPAN_SIGNALS = {span_signal.name: span_signal for span_signal in (*SPAN_SLICES, *AI_SLICES)}
# One summary query per entry: whole services (REQUESTS), then endpoints, databases
# and HTTP domains.
_SUMMARY_SIGNALS = (REQUESTS, *SPAN_SLICES)

# Span filters as (attribute, allowed values) pairs.
_SpanFilters = tuple[tuple[str, tuple[str, ...]], ...]
# Identifies one lookup: everything a footprint depends on besides the stored data.
LookupKey = tuple[SeriesKey, ChangeType, datetime, datetime, tuple[int, ...]]


def _trace_ids(rows: Sequence[SnubaRow], column: str) -> list[str]:
    """The valid trace IDs in `column`: lowercased, deduplicated and sorted."""
    return sorted(
        {
            value.lower()
            for row in rows
            if isinstance(value := row.get(column), str) and _TRACE_ID.fullmatch(value)
        }
    )


def _service(row: SnubaRow) -> Service:
    return Service(int(row["project.id"]), row.get("environment") or "")


def _slice_query_name(span_signal: SpanSignal) -> str:
    return f"slice-{span_signal.name}"


def _sample_window(
    episode: Episode, detected_at: datetime, observation_end: datetime
) -> tuple[datetime, datetime] | None:
    """The time range [start, end) to sample the episode's traces from, given when it was
    `detected_at`.

    Never ends later than `observation_end`. None if that leaves nothing.
    """
    onset = utc(episode.start)
    detected = utc(detected_at)
    if episode.series_key.signal == Signal.NEW_ISSUE:
        # An issue can pass the user threshold long after it started, so sample near detection.
        start = max(onset - _MINUTE, detected - _NEW_ISSUE_LOOKBACK)
        end = detected
    else:
        # From a minute before the episode started through the minute it was detected.
        start = onset - _MINUTE
        last_sampled_minute = min(
            max(detected, onset + _MIN_SAMPLED_AFTER_ONSET), onset + _MAX_SAMPLED_AFTER_ONSET
        )
        end = last_sampled_minute + _MINUTE
    end = min(end, utc(observation_end))
    return (start, end) if start < end else None


def footprint_key(
    episode: Episode, detected_at: datetime, observation_end: datetime
) -> LookupKey | None:
    """The lookup `TraceLookup.footprint` runs for the episode, detected at `detected_at`;
    None if it samples nothing."""
    if episode.change_type in _UNTRACEABLE_CHANGES:
        return None
    if episode.series_key.signal == Signal.NEW_ISSUE and not episode.issue_ids:
        return None
    window = _sample_window(episode, detected_at, observation_end)
    if window is None:
        return None
    start, end = window
    return episode.series_key, episode.change_type, start, end, episode.issue_ids


def _table_query(
    name: str,
    resolver: SearchResolver,
    query: str,
    columns: list[str],
    orderby: list[str],
    limit: int,
) -> TableQuery:
    return TableQuery(
        name=name,
        query_string=query,
        selected_columns=columns,
        orderby=orderby,
        offset=0,
        limit=limit,
        referrer=_REFERRER,
        sampling_mode="HIGHEST_ACCURACY",
        resolver=resolver,
    )


class TraceLookup:
    """Builds trace footprints for the episodes of one organization.

    Results are cached, so asking twice about the same episode costs nothing. To bound
    the query load, only `_MAX_LOOKUPS` episodes are looked up; after that `footprint`
    returns `FOOTPRINT_DEFERRED`.
    """

    def __init__(self, organization: Organization, projects: Sequence[Project]) -> None:
        self.organization = organization
        self.projects = project_map(organization, projects)
        self.span_projects = [
            project for project in self.projects.values() if Spans.filter_project(project)
        ]
        self._finished_lookups: dict[LookupKey, TraceFootprint | None] = {}

    def footprint(
        self, episode: Episode, detected_at: datetime, observation_end: datetime
    ) -> FootprintResult:
        """The trace footprint of the episode, detected at `detected_at`, using only data
        from before `observation_end`.

        None if there is nothing to sample. `FOOTPRINT_DEFERRED` if the lookup budget
        is used up. See `FootprintResult`.
        """
        if not self.span_projects:
            return None
        project = self.projects.get(episode.series_key.project_id)
        if project is None:
            return None
        lookup_key = footprint_key(episode, detected_at, observation_end)
        if lookup_key is None:
            return None
        if lookup_key in self._finished_lookups:
            return self._finished_lookups[lookup_key]
        if len(self._finished_lookups) >= _MAX_LOOKUPS:
            return FOOTPRINT_DEFERRED
        _, _, start, end, _ = lookup_key
        footprint = self._lookup(episode, project, start, end)
        self._finished_lookups[lookup_key] = footprint
        return footprint

    def _lookup(
        self, episode: Episode, project: Project, start: datetime, end: datetime
    ) -> TraceFootprint | None:
        if episode.series_key.signal in _ERROR_SIGNALS:
            trace_ids = self._sample_error_traces(episode, project, start, end)
            if not trace_ids:
                return None
            footprint = self._summarize_traces(trace_ids, start, end)
            # An error's trace can have no spans stored. Then we learned nothing about
            # where it went, so return None rather than an empty footprint.
            return footprint if footprint.slices or footprint.edges else None
        trace_ids = self._sample_span_traces(episode.series_key, project, start, end)
        return self._summarize_traces(trace_ids, start, end) if trace_ids else None

    def _sample_error_traces(
        self, episode: Episode, project: Project, start: datetime, end: datetime
    ) -> list[str]:
        """Trace IDs of the most recent errors in the episode's series that have a trace."""
        key = episode.series_key
        conditions = [
            *error_where(project, start, end),
            Condition(error_env(), Op.EQ, key.env),
            # Skip errors without a trace, or they could fill the whole sample.
            Condition(Column(_ERROR_TRACE_COLUMN), Op.IS_NOT_NULL),
        ]
        if key.signal == Signal.NEW_ISSUE:
            conditions.append(Condition(Column("group_id"), Op.IN, list(episode.issue_ids)))
        elif key.signal == Signal.ERRORS_BY_RELEASE:
            conditions.append(Condition(Column(ERROR_RELEASE), Op.EQ, key.dim_value))
        rows = run_errors(
            self.organization,
            Query(
                match=Entity("events"),
                select=[Column(_ERROR_TRACE_COLUMN)],
                where=conditions,
                orderby=[
                    OrderBy(Column("timestamp"), Direction.DESC),
                    OrderBy(Column("event_id"), Direction.ASC),
                ],
                limit=Limit(_TRACE_SAMPLE_SIZE),
            ),
            _REFERRER,
        )
        return _trace_ids(rows, _ERROR_TRACE_COLUMN)

    def _sample_span_traces(
        self, key: SeriesKey, project: Project, start: datetime, end: datetime
    ) -> list[str]:
        """Trace IDs of the slowest spans in the episode's series."""
        filters: _SpanFilters = ()
        if (span_signal := _SLICED_SPAN_SIGNALS.get(key.signal)) is not None:
            query = span_signal.query
            filters = ((span_signal.dimension, (key.dim_value,)),)
            if key.metric == Metric.FAILURE_RATE:
                query += " !span.status:[ok,cancelled,unknown]"
        elif key.signal == Signal.REQUESTS:
            query = REQUEST_QUERY
        elif key.signal in (Signal.FAILED_REQUESTS, Signal.FAILED_RATE):
            query = FAILED_QUERY
        else:
            return []
        if project not in self.span_projects:
            return []
        resolver = self._resolver([project], start, end, (("environment", (key.env,)), *filters))
        sample = _table_query(
            "sample",
            resolver,
            query,
            ["trace", "span.duration"],
            ["-span.duration", "trace"],
            _TRACE_SAMPLE_SIZE,
        )
        return _trace_ids(Spans.run_bulk_table_queries([sample])["sample"]["data"], "trace")

    def _summarize_traces(
        self, trace_ids: list[str], start: datetime, end: datetime
    ) -> TraceFootprint:
        """Build the footprint of the sampled traces from their spans in every project."""
        resolver = self._resolver(self.span_projects, start, end, (("trace", tuple(trace_ids)),))
        queries = []
        for span_signal in _SUMMARY_SIGNALS:
            dimension = span_signal.dimension
            group_by = [*_SERVICE_COLUMNS, dimension] if dimension else _SERVICE_COLUMNS
            queries.append(
                _table_query(
                    _slice_query_name(span_signal),
                    resolver,
                    span_signal.query,
                    [*group_by, *_SLICE_AGGREGATES],
                    ["-count_unique(trace)", *group_by],
                    _MAX_SLICE_ROWS,
                )
            )
        # A call between services shows up as two spans: an HTTP client span in the
        # caller, and a transaction in the callee whose parent is that span. Fetch both;
        # `_call_edges` pairs them up.
        queries.append(
            _table_query(
                "calls",
                resolver,
                "span.op:http.client",
                [*_SERVICE_COLUMNS, "trace", "span_id", "span.domain"],
                ["trace", "span_id"],
                _MAX_CALL_ROWS,
            )
        )
        queries.append(
            _table_query(
                "transactions",
                resolver,
                REQUEST_QUERY,
                [*_SERVICE_COLUMNS, "trace", "span_id", "parent_span"],
                ["trace", "span_id"],
                _MAX_CALL_ROWS,
            )
        )
        # Every query filters on the same traces, so send them as one batch.
        results = Spans.run_bulk_table_queries(queries)

        slices: dict[ServiceSlice, SliceStats] = {}
        for span_signal in _SUMMARY_SIGNALS:
            rows = results[_slice_query_name(span_signal)]["data"]
            slices.update(self._slice_stats(span_signal, rows, len(trace_ids)))
        return TraceFootprint(
            slices=slices,
            edges=self._call_edges(results["calls"]["data"], results["transactions"]["data"]),
        )

    def _slice_stats(
        self, span_signal: SpanSignal, rows: Sequence[SnubaRow], sampled_traces: int
    ) -> dict[ServiceSlice, SliceStats]:
        """The stats of each slice in the rows of one summary query."""
        dimension = span_signal.dimension
        slices: dict[ServiceSlice, SliceStats] = {}
        for row in rows:
            service = _service(row)
            dim_value = (row.get(dimension) or "") if dimension else ""
            span_count = number(row.get("count_sample()"))
            trace_count = number(row.get("count_unique(trace)"))
            if (
                service.project_id not in self.projects
                or (dimension and not dim_value)
                or not span_count
                or not trace_count
            ):
                continue
            # REQUESTS has no dimension: its rows are whole services.
            signal = span_signal.name if dimension else None
            slices[ServiceSlice(service, signal, dim_value)] = SliceStats(
                trace_share=min(trace_count / sampled_traces, 1.0),
                p95_ms=number(row.get("p95(span.duration)")),
            )
        return slices

    def _call_edges(
        self, call_rows: Sequence[SnubaRow], transaction_rows: Sequence[SnubaRow]
    ) -> Counter[CallEdge]:
        """Count service-to-service calls by pairing each transaction with the HTTP
        client span that is its parent."""
        # Span IDs are only unique within a trace, so match on (trace, span ID).
        client_spans: dict[tuple[str, str | None], tuple[Service, str]] = {}
        for row in call_rows:
            caller = _service(row)
            if row.get("span_id") and row.get("span.domain") and caller.project_id in self.projects:
                client_spans[row["trace"], row["span_id"]] = caller, row["span.domain"]

        edges: Counter[CallEdge] = Counter()
        counted_transactions: set[tuple[str, str]] = set()
        for row in transaction_rows:
            callee = _service(row)
            if callee.project_id not in self.projects:
                continue
            transaction = (row["trace"], row["span_id"])
            if transaction in counted_transactions:
                continue
            client_span = client_spans.get((row["trace"], row.get("parent_span")))
            if client_span is not None:
                caller, domain = client_span
                edges[CallEdge(caller, domain, callee)] += 1
                counted_transactions.add(transaction)
        return edges

    def _resolver(
        self,
        projects: Sequence[Project],
        start: datetime,
        end: datetime,
        filters: _SpanFilters,
    ) -> SearchResolver:
        return Spans.get_resolver(
            SnubaParams(organization=self.organization, projects=projects, start=start, end=end),
            ScopedSpans(filters=filters, disable_aggregate_extrapolation=True),
        )
