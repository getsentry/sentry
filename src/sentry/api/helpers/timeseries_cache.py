import logging
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, fields
from datetime import datetime, timedelta, timezone
from typing import Any, NotRequired, TypedDict, cast

import sentry_sdk
from django.utils import timezone as django_timezone
from rest_framework.request import Request
from sentry_sdk import traces

from sentry import options
from sentry.api.endpoints.timeseries import INGESTION_DELAY
from sentry.cache import default_cache
from sentry.ingestion_delay.status import IngestionDelayStatus
from sentry.search.eap.types import AdditionalQueries, EAPResponse, SearchResolverConfig
from sentry.search.events.fields import is_function
from sentry.search.events.types import SnubaParams
from sentry.snuba.discover import OTHER_KEY, create_result_key
from sentry.snuba.ourlogs import OurLogs
from sentry.snuba.rpc_dataset_common import (
    ProcessedTimeseries,
    check_timeseries_has_data,
    granularity_aligned_window,
)
from sentry.snuba.spans_rpc import Spans
from sentry.snuba.trace_metrics import TraceMetrics
from sentry.utils import json
from sentry.utils.hashlib import md5_text
from sentry.utils.snuba import SnubaTSResult

# Dashboard line/area/bar widgets use this prefix.
DASHBOARD_TIMESERIES_REFERRER_PREFIX = "api.dashboards.widget."

# Bump when the stored value's shape changes, so old values are never read.
CACHE_VERSION = 2
# Snuba's error message for a routing hint it can't decode.
REJECTED_ROUTING_HINT_MESSAGE = "invalid routing_hint"
# We can only store 50mb in cache, a timestamp & 1 aggregate is about 52 bytes, so the actual max is closer to one
# million, doing 500k so we have room to grow
MAX_CACHE_LENGTH = 500_000
# An absolute window that ends within this many buckets of now is cached like a statsPeriod
RECENT_END_BUCKETS = 2
# Only datasets with a measured ingestion delay
CACHEABLE_DATASETS = {Spans, OurLogs, TraceMetrics}

logger = logging.getLogger(__name__)


def max_cache_ttl() -> int:
    return options.get("explore.incremental-timeseries.cache-ttl-seconds")


def is_dashboard_chart_referrer(referrer: str) -> bool:
    """Dashboard line/area/bar queries. Table rows use the same prefix with a `.row` suffix."""
    return (
        referrer.startswith(DASHBOARD_TIMESERIES_REFERRER_PREFIX)
        and "-chart" in referrer
        and not referrer.endswith(".row")
    )


def has_additional_query(additional_queries: AdditionalQueries) -> bool:
    """True when any cross-trace query string is set"""
    return any(
        value.strip()
        for field in fields(additional_queries)
        for value in getattr(additional_queries, field.name) or ()
    )


def ends_near_now(snuba_params: SnubaParams, rollup: int) -> bool:
    """Absolute windows ending near now slide like a statsPeriod"""
    if snuba_params.end is None:
        return False
    return snuba_params.end_date.timestamp() >= django_timezone.now().timestamp() - max(
        RECENT_END_BUCKETS * rollup, INGESTION_DELAY
    )


def cache_candidate(
    request: Request,
    dataset: Any,
    comparison_delta: timedelta | None,
    additional_queries: AdditionalQueries,
    snuba_params: SnubaParams,
    rollup: int,
) -> bool:
    """Check if this query is a good candidate for caching"""
    if (
        dataset not in CACHEABLE_DATASETS
        or comparison_delta is not None
        or has_additional_query(additional_queries)
    ):
        return False
    if request.GET.get("statsPeriod"):
        return True
    if ends_near_now(snuba_params, rollup):
        sentry_sdk.set_attribute("query.cache.ends_near_now", "true")
        return True
    return False


def complete_through_cache_key(cache_key: str) -> str:
    """Sibling key for the latest timestamp believed complete in the stored series."""
    return f"complete_through:{cache_key}"


def merge_from_for_cached_series(
    cached_timestamps: list[int],
    rollup: int,
    cache_key: str,
) -> int | None:
    """Determine the first bucket that must be requeried, None to rescan entirely

    When a complete-through cutoff is present, refresh every bucket whose end is at or
    after that timestamp. Otherwise fall back to the last N buckets covering the assumed
    ingestion delay.
    """
    value = default_cache.get(complete_through_cache_key(cache_key))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        complete_through = float(value)
    else:
        complete_through = None

    if not cached_timestamps:
        return None

    if complete_through is not None and rollup > 0:
        sentry_sdk.set_attribute("query.cache.cutoff", "measured")
        for ts in cached_timestamps:
            if ts + rollup >= complete_through:
                return ts
        return cached_timestamps[-1]

    if rollup <= 0:
        refresh_count = 3
    else:
        refresh_count = max(3, math.ceil(INGESTION_DELAY / rollup) + 1)
    if len(cached_timestamps) <= refresh_count:
        return None
    sentry_sdk.set_attribute("query.cache.cutoff", "fallback")
    return cached_timestamps[-refresh_count]


def create_cache_key(request: Request, snuba_params: SnubaParams, rollup: int) -> str:
    """Identity for one timeseries. The time window is not included; rows are filtered on read.

    Every other query parameter is part of the hash, so a new parameter changes the key
    without another argument here.
    """
    query_params = [
        f"{key}={value}"
        for key in sorted(request.GET)
        if key
        not in {
            "start",
            "end",
            "statsPeriod",
            "utc",
            # Shouldn't get here if this is on anyways
            "skipCache",
            # Handled at the top level
            "project",
            "environment",
            "interval",
        }
        for value in request.GET.getlist(key)
    ]
    identity = json.dumps(
        {
            "organization": snuba_params.organization_id,
            "projects": list(snuba_params.project_ids),
            "environments": sorted(snuba_params.environment_names),
            "rollup": rollup,
            "params": query_params,
        },
        sort_keys=True,
    )
    return f"incremental_timeseries:v{CACHE_VERSION}:{md5_text(identity).hexdigest()}"


class StoredSeries(TypedDict):
    """The value stored under a series' cache key."""

    rows: list[dict[str, Any]]
    # The routing hint of the query that first wrote the series.
    routing_hint: str | None
    # Longest request window merged into the series, in seconds. No request reuses it after that.
    window: NotRequired[int]


@dataclass
class SeriesCache:
    cache_key: str
    cached: list[dict[str, Any]] | None
    cached_timestamps: list[int] | None
    merge_from: int | None
    # The routing hint of the query that first wrote the series.
    routing_hint: str | None = None
    window: int | None = None


@traces.trace
def inspect_cached_series(
    cache_key: str, snuba_params: SnubaParams, rollup: int
) -> tuple[SeriesCache, datetime | None]:
    """Load a series. The datetime is set only when the stored range can be narrowed."""
    cached = cast(StoredSeries | None, default_cache.get(cache_key))
    if not cached:
        return SeriesCache(cache_key, None, None, None), None
    record_cache_read_size(cached)
    cached_timestamps = sorted(int(row["time"]) for row in cached["rows"])
    stored = [dict(row) for row in cached["rows"]]
    state = SeriesCache(
        cache_key, stored, cached_timestamps, None, cached["routing_hint"], cached.get("window")
    )
    # Haven't queried this start before, so don't narrow the scan.
    if not cached_timestamps or cached_timestamps[0] > snuba_params.start_date.timestamp():
        return state, None
    # Narrow the scan based on ingestion delay
    state.merge_from = merge_from_for_cached_series(
        cached_timestamps,
        rollup,
        cache_key,
    )
    # A window starting after the refresh point can't re-read the buckets it would drop, so replace the series
    if rollup > 0 and (cached_timestamps[0] if state.merge_from is None else state.merge_from) < (
        math.floor(snuba_params.start_date.timestamp() / rollup) * rollup
    ):
        sentry_sdk.set_attribute("query.cache.invalid_reason", "starts_after_refresh")
        return SeriesCache(cache_key, None, None, None), None
    if state.merge_from is None:
        return state, None
    return state, datetime.fromtimestamp(state.merge_from, tz=timezone.utc)


@dataclass
class TimeseriesCache:
    candidate: bool = False
    cache_key: str | None = None
    cached: list[dict[str, Any]] | None = None
    cached_timestamps: list[int] | None = None
    filter_start: datetime | None = None
    merge_from: int | None = None
    # Sent with the query so it reads the same tier as the stored series.
    routing_hint: str | None = None
    # Set on the Other series of a top events query.
    is_other: bool = False
    window: int | None = None
    # Set when the series is written, so its cutoff expires with it.
    ttl: int | None = None


def drop_cached_series(loaded: TimeseriesCache) -> TimeseriesCache:
    """Rebuild the series from a full query instead of merging into the stored one."""
    sentry_sdk.set_attribute("query.cache.hit", "false")
    sentry_sdk.set_attribute("query.cache.invalid_reason", "rejected_routing_hint")
    sentry_sdk.set_attribute("query.cache.truncated", "None")
    return TimeseriesCache(
        candidate=loaded.candidate, cache_key=loaded.cache_key, is_other=loaded.is_other
    )


def update_result_with_cache(
    loaded: TimeseriesCache, result: Any, snuba_params: SnubaParams
) -> None:
    if not loaded.candidate or loaded.cache_key is None:
        return
    processed = result.data.get("processed_timeseries")
    cache_key = loaded.cache_key
    cached = loaded.cached
    cached_timestamps = loaded.cached_timestamps
    merge_from = loaded.merge_from
    if processed is not None:
        for row, sample_count, sampling_rate, confidence in zip(
            result.data["data"],
            processed.sample_count,
            processed.sampling_rate,
            processed.confidence,
        ):
            # Keep every y-axis. A single label drops confidence for the other series.
            row["sampleCount"] = {
                key: value for key, value in sample_count.items() if key != "time"
            }
            row["sampleRate"] = {
                key: value for key, value in sampling_rate.items() if key != "time"
            }
            row["confidence"] = {key: value for key, value in confidence.items() if key != "time"}
    fresh_by_time: dict[int, dict[str, Any]] = {}
    for row in result.data["data"]:
        # Top events fill a group with no data across the whole window. Those buckets
        # are zeros and must not replace stored counts.
        if merge_from is not None and row["time"] < merge_from:
            continue
        fresh_by_time[int(row["time"])] = row

    start_ts = snuba_params.start_date.timestamp()
    end_ts = snuba_params.end_date.timestamp()
    if not cached or not cached_timestamps:
        cached = list(result.data["data"])
    else:
        refreshed: list[dict[str, Any]] = []
        cached_by_time: dict[int, dict[str, Any]] = {}
        for row in cached:
            bucket_time = int(row["time"])
            in_refresh = merge_from is not None and bucket_time >= merge_from
            in_request = start_ts <= bucket_time <= end_ts
            if in_refresh or (merge_from is None and in_request):
                fresh = fresh_by_time.get(bucket_time)
                if fresh is None:
                    continue
                row.update(fresh)
            refreshed.append(row)
            cached_by_time[bucket_time] = row
        for bucket_time, row in fresh_by_time.items():
            if bucket_time not in cached_by_time:
                refreshed.append(row)
        cached = refreshed

    cached.sort(key=lambda row: row["time"])
    # Trim only the stored series. The response still needs every bucket in this
    # window, including ones that fall outside the retained tail.
    final_result = [row for row in cached if start_ts <= row["time"] <= end_ts]
    if len(cached) > MAX_CACHE_LENGTH:
        cached = cached[-MAX_CACHE_LENGTH:]
    if processed is not None:
        sample_count = []
        sampling_rate = []
        confidence = []
        for row in final_result:
            for field, restored in (
                ("sampleCount", sample_count),
                ("sampleRate", sampling_rate),
                ("confidence", confidence),
            ):
                stats = row.get(field) or {}
                if not isinstance(stats, dict):
                    stats = {}
                restored.append({"time": row["time"], **stats})
        processed.sample_count = sample_count
        processed.sampling_rate = sampling_rate
        processed.confidence = confidence
    window = math.ceil(end_ts - start_ts)
    if loaded.cached:
        window = max(window, loaded.window or 0)
    # Keep the hint the series was first read with for as long as it is stored, since
    # every refresh merges into rows from that tier.
    stored: StoredSeries = {
        "rows": cached,
        # Snuba sends an empty string when there is no hint.
        "routing_hint": loaded.routing_hint or result.data.get("routing_hint") or None,
        "window": window,
    }
    loaded.ttl = min(max_cache_ttl(), window)
    default_cache.set(cache_key, stored, timeout=loaded.ttl)
    sentry_sdk.metrics.distribution(
        "events.timeseries.cache.ttl",
        loaded.ttl,
        unit="second",
        attributes={"merged": bool(loaded.cached)},
    )
    record_cache_write_size(stored, merged=bool(loaded.cached))
    result.data["data"] = final_result
    result.data["is_cached"] = bool(loaded.cached) and loaded.merge_from is not None


def record_cache_read_size(cached: StoredSeries) -> None:
    """Record the JSON size of the series read from the cache."""
    try:
        sentry_sdk.metrics.distribution(
            "events.timeseries.cache.read_bytes",
            len(json.dumps(cached).encode()),
            unit="byte",
        )
    except Exception:
        logger.exception("events.timeseries.cache.read_bytes")


def record_cache_write_size(cached: StoredSeries, merged: bool) -> None:
    """Record the JSON size of the series written to the cache."""
    try:
        sentry_sdk.metrics.distribution(
            "events.timeseries.cache.write_bytes",
            len(json.dumps(cached).encode()),
            unit="byte",
            attributes={"merged": merged},
        )
    except Exception:
        logger.exception("events.timeseries.cache.write_bytes")


def update_complete_through_cache(loaded: TimeseriesCache, complete_through: float | None) -> None:
    """Store the cutoff measured alongside the series just written, or clear it when the
    measurement gave none. Only call this when a measurement was attempted."""
    if not loaded.candidate or loaded.cache_key is None:
        return
    key = complete_through_cache_key(loaded.cache_key)
    if complete_through is None:
        default_cache.delete(key)
    else:
        default_cache.set(key, complete_through, timeout=loaded.ttl or max_cache_ttl())


def store_complete_through(
    caches: Iterable[TimeseriesCache],
    wait_for_ingestion_delay: Callable[[], IngestionDelayStatus | None] | None,
) -> None:
    """Store the measured cutoff next to each series just written."""
    candidates = [cache for cache in caches if cache.candidate]
    if not candidates or wait_for_ingestion_delay is None:
        return
    status = wait_for_ingestion_delay()
    complete_through = (
        status.complete_through.timestamp()
        if status is not None and status.complete_through is not None
        else None
    )
    for cache in candidates:
        update_complete_through_cache(cache, complete_through)


def record_refresh_buckets(filter_start: datetime, snuba_params: SnubaParams, rollup: int) -> None:
    sentry_sdk.set_attribute(
        "query.cache.refresh_buckets",
        math.ceil((snuba_params.end_date - filter_start).total_seconds() / rollup),
    )


def read_timeseries_cache(
    *,
    disabled_reason: str | None,
    request: Request,
    dataset: Any,
    rollup: int,
    top_events: int,
    comparison_delta: timedelta | None,
    snuba_params: SnubaParams,
    additional_queries: AdditionalQueries,
) -> TimeseriesCache:
    """Load a cached series when this query is allowed to use one."""
    loaded = TimeseriesCache()
    sentry_sdk.set_attribute("query.cache.version", CACHE_VERSION)
    sentry_sdk.set_attribute("query.cache.top_events", "true" if top_events > 0 else "false")
    if disabled_reason is not None:
        sentry_sdk.set_attribute("query.cache.hit", "false")
        sentry_sdk.set_attribute("query.cache.invalid_reason", disabled_reason)
        return loaded

    with traces.start_span("get_cache"):
        if not cache_candidate(
            request,
            dataset,
            comparison_delta,
            additional_queries,
            snuba_params,
            rollup,
        ):
            sentry_sdk.set_attribute("query.cache.invalid_reason", "non_candidate")
            sentry_sdk.set_attribute("query.cache.hit", "false")
            return loaded

        loaded.candidate = True
        if top_events > 0:
            # Each series is keyed on the top events, which the table query finds first.
            loaded.cache_key = create_cache_key(request, snuba_params, rollup)
            return loaded
        state, loaded.filter_start = inspect_cached_series(
            create_cache_key(request, snuba_params, rollup), snuba_params, rollup
        )
        loaded.cache_key = state.cache_key
        loaded.cached = state.cached
        loaded.cached_timestamps = state.cached_timestamps
        loaded.window = state.window
        loaded.merge_from = state.merge_from if loaded.filter_start is not None else None
        if (
            loaded.cached_timestamps
            and loaded.cached_timestamps[0] <= snuba_params.start_date.timestamp()
            and state.routing_hint is not None
        ):
            # Even a full query keeps stored buckets outside this window, so read their tier.
            # A window starting earlier replaces them all, so Snuba picks a tier for it.
            loaded.routing_hint = state.routing_hint
        elif loaded.filter_start is not None:
            # Without the stored tier a shorter window could read a different one.
            loaded.filter_start = None
            loaded.merge_from = None
            sentry_sdk.set_attribute("query.cache.invalid_reason", "missing_routing_hint")
        if loaded.cached is None:
            sentry_sdk.set_attribute("query.cache.hit", "false")
        elif (
            loaded.cached_timestamps
            and loaded.cached_timestamps[0] > snuba_params.start_date.timestamp()
        ):
            sentry_sdk.set_attribute("query.cache.hit", "false")
            sentry_sdk.set_attribute("query.cache.invalid_reason", "missing_start")
            sentry_sdk.set_attribute("query.cache.truncated", "None")
        elif loaded.filter_start is not None:
            sentry_sdk.set_attribute("query.cache.hit", "true")
            sentry_sdk.set_attribute("query.cache.truncated", "by_cache")
            record_refresh_buckets(loaded.filter_start, snuba_params, rollup)
        else:
            sentry_sdk.set_attribute("query.cache.hit", "false")
            sentry_sdk.set_attribute("query.cache.truncated", "None")
    return loaded


def top_events_cache_key(
    cache_key: str, top_events: EAPResponse, groupby_columns: list[str], result_key: str
) -> str:
    """Key for one series of a top events query.

    The ordered group values from the table query are part of the key, so a change in
    which events are on top misses the cache.
    """
    top_data = []
    for row in top_events["data"]:
        top_data.append([row.get(column) for column in groupby_columns])
    identity = json.dumps(
        {
            "cache_key": cache_key,
            "top_events": top_data,
            "series": result_key,
        },
        sort_keys=True,
    )
    return f"incremental_timeseries_top:{md5_text(identity).hexdigest()}"


def empty_top_events_series(
    times: list[int], y_axes: list[str], zerofill_timeseries: bool
) -> ProcessedTimeseries:
    """Buckets for a series that had no data in the queried window."""
    value = 0 if zerofill_timeseries else None
    return ProcessedTimeseries(
        timeseries=[{"time": time, **{axis: value for axis in y_axes}} for time in times],
        confidence=[{"time": time, **{axis: None for axis in y_axes}} for time in times],
        sampling_rate=[{"time": time, **{axis: value for axis in y_axes}} for time in times],
        sample_count=[{"time": time, **{axis: value for axis in y_axes}} for time in times],
    )


def read_top_events_cache(
    loaded: TimeseriesCache,
    top_events: EAPResponse,
    raw_groupby: list[str],
    include_other: bool,
    snuba_params: SnubaParams,
    rollup: int,
) -> tuple[dict[str, TimeseriesCache], datetime | None]:
    """Load the cached series for each top event, plus Other.

    The datetime is set only when every series has a cached tail. One narrowed query
    serves every series, so it starts at the earliest refresh point.
    """
    if not loaded.candidate or loaded.cache_key is None:
        return {}, None
    if len(top_events["data"]) == 0:
        sentry_sdk.set_attribute("query.cache.hit", "false")
        sentry_sdk.set_attribute("query.cache.truncated", "None")
        return {}, None

    groupby_columns = [column for column in raw_groupby if not is_function(column)]
    result_keys = [
        (create_result_key(row, groupby_columns, {}), False) for row in top_events["data"]
    ]
    if include_other:
        result_keys.append((OTHER_KEY, True))

    series_caches: dict[str, TimeseriesCache] = {}
    # Check if each series has a narrowable start
    narrowable_starts: list[datetime] = []
    for result_key, is_other in result_keys:
        state, series_filter_start = inspect_cached_series(
            top_events_cache_key(loaded.cache_key, top_events, groupby_columns, result_key),
            snuba_params,
            rollup,
        )
        if series_filter_start is not None:
            narrowable_starts.append(series_filter_start)
        series_caches[result_key] = TimeseriesCache(
            candidate=True,
            cache_key=state.cache_key,
            cached=state.cached,
            cached_timestamps=state.cached_timestamps,
            is_other=is_other,
            window=state.window,
        )

    if len(narrowable_starts) != len(result_keys):
        sentry_sdk.set_attribute("query.cache.hit", "false")
        sentry_sdk.set_attribute("query.cache.truncated", "None")
        return series_caches, None

    filter_start = min(narrowable_starts)
    for series_cache in series_caches.values():
        series_cache.filter_start = filter_start
        series_cache.merge_from = int(filter_start.timestamp())
    sentry_sdk.set_attribute("query.cache.hit", "true")
    sentry_sdk.set_attribute("query.cache.truncated", "by_cache")
    record_refresh_buckets(filter_start, snuba_params, rollup)
    return series_caches, filter_start


def update_top_events_result_with_cache(
    series_caches: dict[str, TimeseriesCache],
    result: dict[str, SnubaTSResult],
    snuba_params: SnubaParams,
    y_axes: list[str],
    config: SearchResolverConfig,
) -> dict[str, SnubaTSResult]:
    """Merge each top events series with its cached series and store it."""
    if not series_caches or not result:
        return result

    meta = next(iter(result.values())).data["meta"]
    granularity = snuba_params.timeseries_granularity_secs
    start, end = granularity_aligned_window(
        snuba_params.start_date, snuba_params.end_date, granularity
    )
    bucket_times = list(range(start, end, granularity))
    final_result: dict[str, SnubaTSResult] = {}
    for order, (result_key, series_cache) in enumerate(series_caches.items()):
        series = result.get(result_key)
        # The group had no data in the queried window, so the RPC returned no buckets. Every
        # top event still gets a series, but an empty Other is left out entirely.
        if series is None or not series.data["data"]:
            processed = empty_top_events_series(bucket_times, y_axes, config.zerofill_timeseries)
            data = (
                dict(series.data)
                if series is not None
                else {
                    "groupby": None,
                    "is_other": series_cache.is_other,
                    "order": order,
                    "meta": meta,
                }
            )
            data["data"] = processed.timeseries
            data["processed_timeseries"] = processed
            series = SnubaTSResult(
                data, snuba_params.start, snuba_params.end, snuba_params.granularity_secs
            )
        update_result_with_cache(series_cache, series, snuba_params)
        # Other is still stored when empty, so the next request can narrow its query.
        if series.data["is_other"] and not check_timeseries_has_data(series.data["data"], y_axes):
            continue
        final_result[result_key] = series
    return final_result
