"""Collect sparse, bucketed detector inputs from cell-local Snuba datasets.

`collect` builds a `Window` per project and runs a collector per dataset over it:

1. Discover the request environments from Spans; errors keep them measurable.
2. `ErrorCollector`: bound the environments and releases, then count each bucket.
3. `SpanCollector`: request totals, failed requests, then every signal in `SPAN_SLICES`.

Each collector follows the same shape: discover a bounded set of groups, query
each query-sized chunk of the window, reject anything outside the bound
(`IncompleteCollection`), and fill groups the query covered but returned no data
for. Add a span signal by declaring a `SpanSignal`, a metric by adding its
aggregate to `AGGREGATES`, and a dataset with a collector in `_collect_project`.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Literal, NotRequired, TypedDict, overload

import msgspec
from sentry_protos.snuba.v1.endpoint_time_series_pb2 import TimeSeries
from sentry_sdk import traces
from snuba_sdk import (
    And,
    BooleanCondition,
    Column,
    Condition,
    Direction,
    Entity,
    Function,
    Granularity,
    Limit,
    LimitBy,
    Op,
    Or,
    OrderBy,
    Query,
)

from sentry import features
from sentry.anomaly_detection.contracts import (
    Hour,
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    SeriesSlice,
    Signal,
    as_hour,
    as_minute,
)
from sentry.anomaly_detection.evaluation.series import _DERIVED_RATES
from sentry.anomaly_detection.inputs.query import (
    ScopedSpans,
    error_env,
    error_where,
    number,
    project_map,
    run_errors,
    span_attribute_filter,
    utc,
)
from sentry.anomaly_detection.state import client, org_key
from sentry.search.eap.rpc_utils import and_trace_item_filters, or_trace_item_filters
from sentry.search.events.types import SnubaParams, SnubaRow
from sentry.snuba.referrer import Referrer
from sentry.snuba.rpc_dataset_common import LimitBy as SpanLimitBy
from sentry.snuba.spans_rpc import Spans
from sentry.utils import snuba_rpc
from sentry.utils.snuba import SnubaError

if TYPE_CHECKING:
    from sentry.models.organization import Organization
    from sentry.models.project import Project

logger = logging.getLogger(__name__)

Interval = Literal["1m", "1h"]
# A Snuba dataset that keeps its own environment inventory.
InventoryDataset = Literal["errors", "spans", "ai_calls"]
# (bucket, environment) pairs that served requests.
ServedBuckets = frozenset[tuple[datetime, str]]

MAX_ENVIRONMENTS = 8
MAX_SLICES = 10
_BUCKETS_PER_QUERY = 96
_ENVIRONMENT_LOOKBACK = timedelta(days=1)
# Environment discovery scans the lookback; minute runs reuse it this long. A cached
# request ranking is topped up with the traffic since it was built, and errors always
# measure the current window's environments, so only quiet-window coverage of a
# brand-new errors environment can lag by up to this TTL.
_ENVIRONMENT_CACHE_TTL = timedelta(minutes=10)
# Cached inventories are keyed without their window and shared with the live worker, so
# collecting a past window must neither read nor overwrite them.
_ENVIRONMENT_CACHE_ENABLED: ContextVar[bool] = ContextVar(
    "anomaly_detection_environment_cache", default=True
)
_REFERRER = Referrer.ANOMALY_DETECTION_COLLECT.value
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

ERROR_USER = "tags[sentry:user]"
ERROR_RELEASE = "tags[sentry:release]"
ERROR_METRICS = (Metric.COUNT, Metric.COUNT_UNIQUE_USER)
SPAN_COUNTS = (Metric.COUNT, Metric.COUNT_SAMPLE)
SPAN_LATENCY = (*SPAN_COUNTS, Metric.P95_DURATION)
# The query aggregate of each collected metric, also its key in returned points.
AGGREGATES = {
    Metric.COUNT: "count()",
    Metric.COUNT_SAMPLE: "count_sample()",
    Metric.COUNT_UNIQUE_USER: "count_unique(user)",
    Metric.P95_DURATION: "p95(span.duration)",
    Metric.FAILURE_RATE: "failure_rate()",
    Metric.COST: "sum(gen_ai.cost.total_tokens)",
}
# Metrics derived from sampled spans: unknown in a bucket without samples.
_SAMPLED_METRICS = (Metric.P95_DURATION, Metric.FAILURE_RATE)
REQUEST_QUERY = "is_transaction:true"
FAILED_QUERY = f"{REQUEST_QUERY} http.response_status_code:>=500"


class IncompleteCollection(RuntimeError):
    """A response violated a collection bound; don't advance over incomplete data."""


@dataclass(frozen=True)
class Window[T: datetime]:
    """One project's collection range [start, end), in buckets of `step` typed by `bucket`."""

    organization: Organization
    project: Project
    start: T
    end: T
    step: timedelta
    bucket: Callable[[datetime], T]  # Checks and types a bucket start, e.g. as_minute.

    @property
    def granularity_secs(self) -> int:
        return int(self.step.total_seconds())

    def buckets(self) -> list[T]:
        """The start of every bucket in the window."""
        count = (self.end - self.start) // self.step
        return [self.bucket(self.start + index * self.step) for index in range(count)]

    def contains(self, timestamp: datetime) -> bool:
        return self.start <= timestamp < self.end

    def is_bucket(self, timestamp: datetime) -> bool:
        return self.contains(timestamp) and not (timestamp - self.start) % self.step

    def parse(self, value: datetime | str | int) -> T:
        """A response timestamp as one of the window's bucket starts."""
        timestamp = utc(value)
        if not self.is_bucket(timestamp):
            raise IncompleteCollection(f"Unexpected time series timestamp {timestamp}")
        return self.bucket(timestamp)

    def chunks(self) -> Iterator[Window[T]]:
        """Split into consecutive windows of at most `_BUCKETS_PER_QUERY` buckets."""
        width = self.step * _BUCKETS_PER_QUERY
        start = self.start
        while start < self.end:
            boundary = min(start + width, self.end)
            yield replace(self, start=start, end=boundary)
            start = boundary

    def can_reuse_inventory(self, end: datetime) -> bool:
        """Whether an environment inventory built for a window ending at `end` fits this one.

        It must end shortly before this window starts: one from a retry, a gap, or a replay of
        another period doesn't.
        """
        return self.start - _ENVIRONMENT_CACHE_TTL <= end <= self.start

    def with_lookback(self) -> Window[T]:
        """The window extended back over the environment discovery lookback."""
        return replace(self, start=self.start - _ENVIRONMENT_LOOKBACK)

    def error_where(self) -> list[Condition]:
        return error_where(self.project, self.start, self.end)

    def snuba_params(self) -> SnubaParams:
        return SnubaParams(
            organization=self.organization,
            projects=[self.project],
            start=self.start,
            end=self.end,
        )

    def timeseries_params(self) -> SnubaParams:
        """Snuba params that bucket by the window's step."""
        return replace(self.snuba_params(), granularity_secs=self.granularity_secs)


# Environment discovery


def _environment_key[T: datetime](window: Window[T], dataset: InventoryDataset) -> str:
    return org_key(
        window.organization.id,
        "environments",
        "v2",
        str(window.project.id),
        dataset,
        str(window.granularity_secs),
    )


@contextmanager
def bypass_environment_cache() -> Iterator[None]:
    """Discover environments with fresh lookback scans, without reading or writing the cache."""
    token = _ENVIRONMENT_CACHE_ENABLED.set(False)
    try:
        yield
    finally:
        _ENVIRONMENT_CACHE_ENABLED.reset(token)


def _cached_inventory[T](key: str, type_: type[T]) -> T | None:
    if not _ENVIRONMENT_CACHE_ENABLED.get():
        return None
    value = client().get(key)
    if value is None:
        return None
    try:
        return msgspec.msgpack.decode(value, type=type_)
    except msgspec.DecodeError:
        return None


def _cache_inventory(key: str, inventory: object) -> None:
    if not _ENVIRONMENT_CACHE_ENABLED.get():
        return
    client().set(key, msgspec.msgpack.encode(inventory), ex=_ENVIRONMENT_CACHE_TTL)


def _span_environments[T: datetime](
    window: Window[T], query: str, *, dimension: str = ""
) -> dict[str, float]:
    """Count the busiest environments, merging null and empty into the "" scope."""
    # Null and empty are separate groups of the one "" scope; one extra row keeps the
    # limit's worth of scopes when both rank.
    response = Spans.run_table_query(
        params=window.snuba_params(),
        query_string=query,
        selected_columns=["environment", "count()"],
        orderby=["-count()", "environment"],
        offset=0,
        limit=MAX_ENVIRONMENTS + 1,
        referrer=_REFERRER,
        config=ScopedSpans(named_dimension=dimension),
    )
    counts: dict[str, float] = defaultdict(float)
    for row in response["data"]:
        counts[row.get("environment") or ""] += number(row.get("count()")) or 0.0
    busiest = sorted(counts, key=lambda env: (-counts[env], env))[:MAX_ENVIRONMENTS]
    return {env: counts[env] for env in busiest}


class RequestInventory(msgspec.Struct, frozen=True):
    """Request scope counts over a lookback that ends at `end`."""

    end: datetime
    counts: dict[str, float]


def _request_environments[T: datetime](window: Window[T]) -> tuple[str, ...]:
    """Rank request scopes over the lookback, so a silent window still reports zeros.

    A cached ranking adds the traffic since it was built, so it ranks a new
    environment as a fresh lookback scan would.
    """
    key = _environment_key(window, "spans")
    cached = _cached_inventory(key, RequestInventory)
    counts: dict[str, float]
    if cached is None or not window.can_reuse_inventory(cached.end):
        counts = _span_environments(window.with_lookback(), REQUEST_QUERY)
        _cache_inventory(key, RequestInventory(window.end, counts))
    else:
        counts = defaultdict(float, cached.counts)
        recent = replace(window, start=window.bucket(cached.end))
        for env, count in _span_environments(recent, REQUEST_QUERY).items():
            counts[env] += count
    return tuple(sorted(counts, key=lambda env: (-counts[env], env))[:MAX_ENVIRONMENTS])


def _ai_environments[T: datetime](window: Window[T]) -> tuple[str, ...]:
    """AI call scopes over the lookback, so a silent window still reports zeros."""
    key = _environment_key(window, "ai_calls")
    cached = _cached_inventory(key, RequestInventory)
    if cached is not None and window.can_reuse_inventory(cached.end):
        return tuple(cached.counts)
    counts = _span_environments(window.with_lookback(), AI_CALLS.query)
    _cache_inventory(key, RequestInventory(window.end, counts))
    return tuple(counts)


# Errors


class ErrorInventory(msgspec.Struct, frozen=True):
    """Errors environments, busiest first, over a lookback that ends at `end`."""

    end: datetime
    environments: list[str]


@dataclass(frozen=True)
class ErrorQuery:
    """An errors time series and the slices it covers."""

    signal: Signal
    groupby: tuple[Column | Function, ...]
    condition: Condition | BooleanCondition
    slices: frozenset[SeriesSlice]


@dataclass(frozen=True)
class ErrorCollector[T: datetime]:
    """Errors of one project window, per environment and per release."""

    window: Window[T]
    request_envs: tuple[str, ...]

    def collect(self) -> Iterator[SeriesRow[T]]:
        current_envs = self._busiest_environments(self.window.error_where(), MAX_ENVIRONMENTS)
        envs = self._measured_environments(current_envs)
        if not envs:
            return
        queries = self._queries(envs, self._top_releases(current_envs))
        for chunk in self.window.chunks():
            for query in queries:
                yield from self._series(chunk, query)

    def _busiest_environments(self, where: list[Condition], limit: int) -> list[str]:
        """The `limit` environments with the most errors matching `where`, busiest first."""
        count = Function("count", [])
        rows = run_errors(
            self.window.organization,
            Query(
                match=Entity("events"),
                select=[count],
                where=where,
                groupby=[error_env("env")],
                orderby=[OrderBy(count, Direction.DESC), OrderBy(Column("env"), Direction.ASC)],
                limit=Limit(limit),
            ),
            _REFERRER,
        )
        envs: list[str] = [row["env"] for row in rows]
        if len(envs) > limit or len(set(envs)) != len(envs):
            raise IncompleteCollection("Errors environment query exceeded its grouping bound")
        return envs

    def _measured_environments(self, current_envs: list[str]) -> list[str]:
        """Current errors and request scopes, then recently active scopes in any free slots.

        Keeps recently active errors-only scopes measurable through a quiet window.
        Current errors take priority, and history never evicts a request scope.
        """
        envs = list(dict.fromkeys([*current_envs, *self.request_envs]))
        free_slots = MAX_ENVIRONMENTS - len(current_envs)
        if not free_slots:
            return envs
        covered = set(envs)
        prior = [name for name in self._prior_environments() if name not in covered]
        return envs + prior[:free_slots]

    def _prior_environments(self) -> list[str]:
        """Errors environments ranked over the lookback, cached between runs.

        The ranking doesn't exclude current or request scopes: at most
        MAX_ENVIRONMENTS of each can precede the prior ones, so twice the bound
        always fills every free slot.
        """
        key = _environment_key(self.window, "errors")
        cached = _cached_inventory(key, ErrorInventory)
        if cached is not None and self.window.can_reuse_inventory(cached.end):
            return cached.environments
        environments = self._busiest_environments(
            self.window.with_lookback().error_where(), 2 * MAX_ENVIRONMENTS
        )
        _cache_inventory(key, ErrorInventory(self.window.end, environments))
        return environments

    def _top_releases(self, envs: list[str]) -> dict[str, list[str]]:
        """The busiest `MAX_SLICES` releases of each environment, keyed by environment."""
        if not envs:
            return {}
        count = Function("count", [])
        release = Column(ERROR_RELEASE)
        cap = len(envs) * MAX_SLICES
        rows = run_errors(
            self.window.organization,
            Query(
                match=Entity("events"),
                select=[count],
                where=[
                    *self.window.error_where(),
                    Condition(error_env(), Op.IN, envs),
                    Condition(release, Op.NEQ, ""),
                ],
                groupby=[error_env("env"), release],
                orderby=[OrderBy(count, Direction.DESC), OrderBy(release, Direction.ASC)],
                limitby=LimitBy([Column("env")], MAX_SLICES),
                limit=Limit(cap + 1),
            ),
            _REFERRER,
        )
        releases: dict[str, list[str]] = defaultdict(list)
        for row in rows:
            if row["env"] not in envs:
                raise IncompleteCollection("Unexpected release environment")
            if row[ERROR_RELEASE]:
                releases[row["env"]].append(row[ERROR_RELEASE])
        if len(rows) > cap or any(len(values) > MAX_SLICES for values in releases.values()):
            raise IncompleteCollection("Errors release query exceeded grouping bound")
        return releases

    def _queries(self, envs: list[str], releases: dict[str, list[str]]) -> list[ErrorQuery]:
        project_id = self.window.project.id
        env, env_group = error_env(), error_env("env")
        queries = [
            ErrorQuery(
                signal=Signal.ERRORS,
                groupby=(env_group,),
                condition=Condition(env, Op.IN, envs),
                slices=frozenset(SeriesSlice(project_id, name, Signal.ERRORS) for name in envs),
            )
        ]
        if releases:
            release = Column(ERROR_RELEASE)
            conditions = [
                And([Condition(env, Op.EQ, name), Condition(release, Op.IN, values)])
                for name, values in releases.items()
            ]
            queries.append(
                ErrorQuery(
                    signal=Signal.ERRORS_BY_RELEASE,
                    groupby=(env_group, release),
                    condition=Or(conditions) if len(conditions) > 1 else conditions[0],
                    slices=frozenset(
                        SeriesSlice(project_id, name, Signal.ERRORS_BY_RELEASE, value)
                        for name, values in releases.items()
                        for value in values
                    ),
                )
            )
        return queries

    def _series(self, chunk: Window[T], query: ErrorQuery) -> Iterator[SeriesRow[T]]:
        """Count errors and users per bucket of `chunk`, using native time grouping.

        Only groups the successful, bounded query covered are filled with zeros.
        """
        buckets = chunk.buckets()
        cap = len(query.slices) * len(buckets)
        # Snuba's distinct count ignores empty user tags without dropping those errors from count().
        users = Function("uniq", [Column(ERROR_USER)], "users")
        rows = run_errors(
            self.window.organization,
            Query(
                match=Entity("events"),
                select=[Function("count", []), users],
                where=[*chunk.error_where(), query.condition],
                groupby=[Column("time"), *query.groupby],
                granularity=Granularity(chunk.granularity_secs),
                limit=Limit(cap + 1),
            ),
            _REFERRER,
        )
        if len(rows) > cap:
            raise IncompleteCollection("Errors time series exceeded its row bound")

        seen: set[tuple[T, SeriesSlice]] = set()
        for row in rows:
            timestamp = chunk.parse(row["time"])
            group = SeriesSlice(
                self.window.project.id, row["env"], query.signal, row.get(ERROR_RELEASE) or ""
            )
            if group not in query.slices or (timestamp, group) in seen:
                raise IncompleteCollection("Unexpected or duplicate error time series bucket")
            seen.add((timestamp, group))
            values = {Metric.COUNT: row.get("count()"), Metric.COUNT_UNIQUE_USER: row.get("users")}
            for metric in ERROR_METRICS:
                yield SeriesRow(timestamp, group.series(metric), number(values[metric]))

        for timestamp in buckets:
            for group in sorted(query.slices):
                if (timestamp, group) in seen:
                    continue
                for metric in ERROR_METRICS:
                    yield SeriesRow(timestamp, group.series(metric), 0.0)


# Spans


@dataclass(frozen=True)
class SpanSignal:
    name: Signal
    query: str
    dimension: str  # Span attribute that slices the signal; empty for service totals.
    metrics: tuple[Metric, ...]


REQUESTS = SpanSignal(Signal.REQUESTS, REQUEST_QUERY, "", SPAN_COUNTS)
FAILED_REQUESTS = SpanSignal(Signal.FAILED_REQUESTS, FAILED_QUERY, "", SPAN_COUNTS)
AI_CALLS = SpanSignal(
    Signal.AI_CALLS, "gen_ai.operation.type:ai_client", "", (*SPAN_COUNTS, Metric.COST)
)
# Sliced signals measure the environments of REQUEST_QUERY, or discover their own.
SPAN_SLICES = (
    SpanSignal(
        Signal.ENDPOINTS, REQUEST_QUERY, "transaction", (*SPAN_LATENCY, Metric.FAILURE_RATE)
    ),
    SpanSignal(Signal.OUTBOUND_DB, "span.category:db", "db.name", SPAN_LATENCY),
    SpanSignal(
        Signal.OUTBOUND_HTTP,
        "span.op:http.client",
        "span.domain",
        (*SPAN_LATENCY, Metric.FAILURE_RATE),
    ),
)
AI_SLICES = (
    SpanSignal(
        Signal.AI_MODELS,
        "gen_ai.operation.type:ai_client",
        "gen_ai.request.model",
        (*SPAN_COUNTS, Metric.FAILURE_RATE),
    ),
    SpanSignal(
        Signal.AI_TOOLS,
        "gen_ai.operation.type:tool",
        "gen_ai.tool.name",
        (*SPAN_COUNTS, Metric.FAILURE_RATE),
    ),
)


class SeriesQuery(TypedDict):
    """The events or events-stats query collection runs for a series' signal.

    A sliced signal is measured grouped by `group_by`; the evidence's `dimension_value` names
    the row that moved. Signals measured as one total have no `group_by`.
    """

    dataset: Literal["errors", "spans"]
    aggregate: str
    query: str
    group_by: NotRequired[str]
    # Derived rates divide this query by another one.
    per: NotRequired[SeriesQuery]


# Defined beside its base: on Python 3.14, msgspec resolves inherited annotations in the
# subclass's module.
class FiringSeries(SeriesQuery, total=False):
    dimension_value: str


_SPAN_SIGNALS = {
    signal.name: signal
    for signal in (REQUESTS, FAILED_REQUESTS, AI_CALLS, *SPAN_SLICES, *AI_SLICES)
}
_ERROR_SLICES = {Signal.ERRORS_BY_RELEASE: "release", Signal.NEW_ISSUE: "issue.id"}


# TODO: Collection should declare each signal's public query once, errors and derived rates
# included, so this becomes a lookup instead of restating queries that can drift. Make
# evaluation.series' _DERIVED_RATES public, or move it, as part of that.
def series_query(key: SeriesKey) -> SeriesQuery:
    """The query collection ran for the series' signal."""
    if key.signal in _DERIVED_RATES:
        events, _ = _DERIVED_RATES[key.signal]
        numerator = series_query(key._replace(signal=events, metric=Metric.COUNT))
        numerator["per"] = series_query(key._replace(signal=Signal.REQUESTS, metric=Metric.COUNT))
        return numerator
    if key.signal in _SPAN_SIGNALS:
        span = _SPAN_SIGNALS[key.signal]
        series = SeriesQuery(dataset="spans", aggregate=AGGREGATES[key.metric], query=span.query)
        group_by = span.dimension
    else:
        series = SeriesQuery(
            dataset="errors", aggregate=AGGREGATES.get(key.metric, "count()"), query=""
        )
        group_by = _ERROR_SLICES.get(key.signal, "")
    if group_by:
        series["group_by"] = group_by
    return series


@dataclass(frozen=True)
class SpanQuery:
    """A signal's slices that all name an environment, or all lack one.

    The timeseries RPC can stringify a null group as "None", so the missing/empty
    environment is filtered separately and not grouped by environment.
    """

    signal: SpanSignal
    slices: tuple[SeriesSlice, ...]
    missing_env: bool
    # When set, an empty bucket only counts zero where its environment served requests.
    served: ServedBuckets | None = None

    @property
    def fields(self) -> list[str]:
        if self.signal.dimension:
            return ["environment", self.signal.dimension]
        return ["environment"]

    @property
    def groupby(self) -> list[str]:
        return self.fields[1:] if self.missing_env else self.fields

    @property
    def aggregates(self) -> list[str]:
        return [AGGREGATES[metric] for metric in self.signal.metrics]

    def filter_values(self, group: SeriesSlice) -> tuple[str, ...]:
        """The slice's value for each of `fields`."""
        return (group.env, group.dim_value)[: len(self.fields)]

    def counts_zero(self, timestamp: datetime, group: SeriesSlice) -> bool:
        return self.served is None or (timestamp, group.env) in self.served


@dataclass(frozen=True)
class SpanCollector[T: datetime]:
    """Request totals and sliced span signals of one project window."""

    window: Window[T]
    request_envs: tuple[str, ...]

    def collect(self) -> Iterator[SeriesRow[T]]:
        requests = list(self._series(REQUESTS, self._totals(REQUESTS)))
        yield from requests
        # Failed requests only count zero where requests were actually served.
        served = frozenset(
            (row.ts, row.key.env)
            for row in requests
            if row.key.metric == Metric.COUNT and row.value is not None and row.value > 0
        )
        yield from self._series(FAILED_REQUESTS, self._totals(FAILED_REQUESTS), served=served)
        for signal in SPAN_SLICES:
            yield from self._series(signal, self._slices(signal))
        if features.has("projects:anomaly-detector-ai-signals", self.window.project):
            try:
                for signal in AI_SLICES:
                    yield from self._series(signal, self._slices(signal))
                ai_envs = _ai_environments(self.window)
                yield from self._series(AI_CALLS, [self._slice(AI_CALLS, env) for env in ai_envs])
            except (SnubaError, IncompleteCollection):
                logger.exception("anomaly_detection.ai_collection_failed")

    def _slice(self, signal: SpanSignal, env: str, dim_value: str = "") -> SeriesSlice:
        return SeriesSlice(self.window.project.id, env, signal.name, dim_value)

    def _totals(self, signal: SpanSignal) -> list[SeriesSlice]:
        """The signal's total in each request environment."""
        return [self._slice(signal, env) for env in self.request_envs]

    def _slices(self, signal: SpanSignal) -> list[SeriesSlice]:
        """The busiest `MAX_SLICES` dimension values of each environment."""
        if signal.query == REQUEST_QUERY:
            envs = self.request_envs
        else:
            envs = tuple(_span_environments(self.window, signal.query, dimension=signal.dimension))
        if not envs:
            return []
        fields = ["environment", signal.dimension]
        # LIMIT BY partitions null and empty environments separately, though both
        # are the "" scope, so that scope gets room for two partitions.
        partitions = len(envs) + int("" in envs)
        limit = partitions * MAX_SLICES
        response = Spans.run_table_query(
            params=self.window.snuba_params(),
            query_string=signal.query,
            selected_columns=[*fields, "count()"],
            orderby=["-count()", *fields],
            offset=0,
            limit=limit + 1,
            referrer=_REFERRER,
            config=ScopedSpans(filters=(("environment", envs),), named_dimension=signal.dimension),
            limit_by=SpanLimitBy(columns=["environment"], limit=MAX_SLICES),
        )
        data = response["data"]
        if len(data) > limit:
            raise IncompleteCollection("Spans group discovery exceeded its partition limit")
        counts: dict[SeriesSlice, float] = defaultdict(float)
        for row in data:
            env, dim_value = (row.get(field) or "" for field in fields)
            counts[self._slice(signal, env, dim_value)] += number(row.get("count()")) or 0.0
        if any(group.env not in envs or not group.dim_value for group in counts):
            raise IncompleteCollection("Unexpected Spans slice group")
        # Merged, the two "" partitions can hold more than MAX_SLICES values; keep
        # the busiest. A value outside one partition's top slices is undercounted,
        # which only affects which slices are chosen, not what they measure.
        slices: list[SeriesSlice] = []
        kept: dict[str, int] = defaultdict(int)
        for group in sorted(counts, key=lambda group: (-counts[group], group)):
            if kept[group.env] < MAX_SLICES:
                kept[group.env] += 1
                slices.append(group)
        return slices

    def _series(
        self,
        signal: SpanSignal,
        slices: list[SeriesSlice],
        *,
        served: ServedBuckets | None = None,
    ) -> Iterator[SeriesRow[T]]:
        for missing_env in (False, True):
            scoped = tuple(group for group in slices if (group.env == "") == missing_env)
            if not scoped:
                continue
            query = SpanQuery(signal, scoped, missing_env, served)
            for chunk in self.window.chunks():
                yield from self._query_series(chunk, query)

    def _query_series(self, chunk: Window[T], query: SpanQuery) -> Iterator[SeriesRow[T]]:
        present: set[tuple[T, SeriesSlice]] = set()
        for group, points in self._fetch_points(chunk, query).items():
            rows = list(self._rows(chunk, query.signal, group, points))
            present.update((row.ts, group) for row in rows)
            yield from rows

        # Every covered group was measured in every bucket: no traffic counts 0, and
        # its latency and failure share are unknown.
        for timestamp in chunk.buckets():
            for group in query.slices:
                if (timestamp, group) in present or not query.counts_zero(timestamp, group):
                    continue
                for metric in query.signal.metrics:
                    value = None if metric in _SAMPLED_METRICS else 0.0
                    yield SeriesRow(timestamp, group.series(metric), value)

    def _fetch_points(
        self, chunk: Window[T], query: SpanQuery
    ) -> dict[SeriesSlice, list[SnubaRow]]:
        """Query the chunk's time series and return each slice's measured points in it."""
        config = ScopedSpans()
        params = chunk.timeseries_params()
        resolver = Spans.get_resolver(params, config)
        group_filter = or_trace_item_filters(
            *(
                and_trace_item_filters(
                    *(
                        span_attribute_filter(resolver, field, (value,))
                        for field, value in zip(query.fields, query.filter_values(group))
                    )
                )
                for group in query.slices
            )
        )
        aggregates = query.aggregates
        request, _, columns, _ = Spans.get_timeseries_query(
            search_resolver=resolver,
            params=params,
            query_string=query.signal.query,
            y_axes=aggregates,
            groupby=query.groupby,
            referrer=_REFERRER,
            sampling_mode=None,
            extra_conditions=group_filter,
        )
        response = snuba_rpc.timeseries_rpc([request])[0]

        bucket_count = len(chunk.buckets())
        series_by_group: dict[SeriesSlice, list[TimeSeries]] = defaultdict(list)
        for series in response.result_timeseries:
            attributes = series.group_by_attributes
            values = [attributes.get(column.internal_name, "") for column in columns]
            if query.missing_env:
                values.insert(0, "")
            group = self._slice(query.signal, *values)
            if group not in query.slices:
                raise IncompleteCollection("Unexpected group in Spans time series")
            if series.label not in aggregates or len(series.buckets) > bucket_count:
                raise IncompleteCollection("Unexpected metric or bucket count in Spans time series")
            if len(series.buckets) != len(series.data_points):
                raise IncompleteCollection(
                    "Spans time series did not return a value for every bucket"
                )
            series_by_group[group].append(series)

        points_by_group: dict[SeriesSlice, list[SnubaRow]] = {}
        for group, group_series in series_by_group.items():
            if len(group_series) != len({series.label for series in group_series}):
                raise IncompleteCollection("Duplicate group/metric in Spans time series")
            # EAP emits a placeholder with null for every aggregate in an empty bucket.
            # Missing or partially populated metrics remain unknown rather than being
            # synthesized as zero.
            points_by_group[group] = [
                point
                for point in Spans.process_timeseries_list(group_series, config).timeseries
                if chunk.contains(utc(point["time"]))
                and not all(
                    aggregate in point and point[aggregate] is None for aggregate in aggregates
                )
            ]
        return points_by_group

    def _rows(
        self, chunk: Window[T], signal: SpanSignal, group: SeriesSlice, points: Sequence[SnubaRow]
    ) -> Iterator[SeriesRow[T]]:
        for point in points:
            timestamp = chunk.parse(point["time"])
            has_samples = bool(number(point.get(AGGREGATES[Metric.COUNT_SAMPLE])))
            for metric in signal.metrics:
                aggregate = AGGREGATES[metric]
                if aggregate not in point:
                    continue
                value = number(point[aggregate])
                if metric in _SAMPLED_METRICS and not has_samples:
                    value = None
                yield SeriesRow(timestamp, group.series(metric), value)


# Entry point


@overload
def collect(
    organization: Organization,
    projects: Sequence[Project],
    start: datetime,
    end: datetime,
    interval: Literal["1m"],
) -> list[SeriesRow[Minute]]: ...


@overload
def collect(
    organization: Organization,
    projects: Sequence[Project],
    start: datetime,
    end: datetime,
    interval: Literal["1h"],
) -> list[SeriesRow[Hour]]: ...


@traces.trace
def collect(
    organization: Organization,
    projects: Sequence[Project],
    start: datetime,
    end: datetime,
    interval: Interval,
) -> list[SeriesRow[Minute]] | list[SeriesRow[Hour]]:
    """Collect measurements in [start, end), with bucket-aligned UTC timestamps.

    Group discovery bounds the active environments and slices. Only covered
    request and error scopes can report zero; query failures propagate, except for
    AI signals.
    """
    if interval == "1m":
        return _collect(organization, projects, start, end, timedelta(minutes=1), as_minute)
    return _collect(organization, projects, start, end, timedelta(hours=1), as_hour)


def _collect[T: datetime](
    organization: Organization,
    projects: Sequence[Project],
    start: datetime,
    end: datetime,
    step: timedelta,
    bucket: Callable[[datetime], T],
) -> list[SeriesRow[T]]:
    start, end = utc(start), utc(end)
    if start >= end:
        return []
    if any((value - _EPOCH) % step for value in (start, end)):
        raise ValueError("Anomaly collection window must align with its bucket boundaries")

    rows: list[SeriesRow[T]] = []
    for project in project_map(organization, projects).values():
        window = Window(organization, project, bucket(start), bucket(end), step, bucket)
        rows.extend(_collect_project(window))
    return rows


def _collect_project[T: datetime](window: Window[T]) -> Iterator[SeriesRow[T]]:
    if not Spans.filter_project(window.project):
        yield from ErrorCollector(window, request_envs=()).collect()
        return
    # Discover traffic scopes even when the collection window itself is silent.
    request_envs = _request_environments(window)
    yield from ErrorCollector(window, request_envs).collect()
    yield from SpanCollector(window, request_envs).collect()
