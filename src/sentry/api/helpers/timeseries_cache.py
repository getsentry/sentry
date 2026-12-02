import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from datetime import datetime, timedelta, timezone
from typing import Any, cast

import sentry_sdk
from rest_framework.request import Request
from sentry_sdk import traces

from sentry.api.endpoints.timeseries import INGESTION_DELAY
from sentry.cache import default_cache
from sentry.search.eap.types import AdditionalQueries
from sentry.search.events.types import SnubaParams
from sentry.snuba.ourlogs import OurLogs
from sentry.snuba.spans_rpc import Spans
from sentry.snuba.trace_metrics import TraceMetrics
from sentry.utils import json
from sentry.utils.hashlib import md5_text

# Dashboard line/area/bar widgets use this prefix.
DASHBOARD_TIMESERIES_REFERRER_PREFIX = "api.dashboards.widget."

INCREMENTAL_CACHE_TTL = int(timedelta(hours=24).total_seconds())
# We can only store 50mb in cache, a timestamp & 1 aggregate is about 52 bytes, so the actual max is closer to one
# million, doing 500k so we have room to grow
MAX_CACHE_LENGTH = 500_000
# Only datasets with a measured ingestion delay
CACHEABLE_DATASETS = {Spans, OurLogs, TraceMetrics}

logger = logging.getLogger(__name__)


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


def cache_candidate(
    request: Request,
    dataset: Any,
    top_events: int,
    comparison_delta: timedelta | None,
    additional_queries: AdditionalQueries,
) -> bool:
    """Check if this query is a good candidate for caching"""
    if (
        dataset not in CACHEABLE_DATASETS
        or not request.GET.get("statsPeriod")
        or top_events != 0
        or comparison_delta is not None
        or has_additional_query(additional_queries)
    ):
        return False
    return True


def add_cache_time_filter(query: str, filter_start: datetime) -> str:
    """AND the cache window onto the whole query.

    This is so the request meta still has the full time window so snuba requests the same tier as before, but we still
    only need to scan a few buckets
    """
    condition = (
        f"timestamp:>={filter_start.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}"
    )
    stripped = query.strip()
    if not stripped:
        return condition
    return f"({stripped}) {condition}"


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
    return f"incremental_timeseries:{md5_text(identity).hexdigest()}"


@dataclass
class SeriesCache:
    cache_key: str
    cached: list[dict[str, Any]] | None
    cached_timestamps: list[int] | None
    merge_from: int | None


@traces.trace
def inspect_cached_series(
    cache_key: str, snuba_params: SnubaParams, rollup: int
) -> tuple[SeriesCache, datetime | None]:
    """Load a series. The datetime is set only when the stored range can be narrowed."""
    cached = default_cache.get(cache_key)
    if not cached:
        return SeriesCache(cache_key, None, None, None), None
    record_cache_read_size(cached)
    cached_rows = cast(Sequence[Mapping[str, Any]], cached)
    cached_timestamps = sorted(int(row["time"]) for row in cached_rows)
    stored = [dict(row) for row in cached_rows]
    # Haven't queried this start before, so don't narrow the scan.
    if not cached_timestamps or cached_timestamps[0] > snuba_params.start_date.timestamp():
        return SeriesCache(cache_key, stored, cached_timestamps, None), None
    # Narrow the scan based on ingestion delay
    merge_from = merge_from_for_cached_series(
        cached_timestamps,
        rollup,
        cache_key,
    )
    if merge_from is None:
        return SeriesCache(cache_key, stored, cached_timestamps, None), None
    return (
        SeriesCache(cache_key, stored, cached_timestamps, merge_from),
        datetime.fromtimestamp(merge_from, tz=timezone.utc),
    )


@dataclass
class TimeseriesCache:
    candidate: bool = False
    cache_key: str | None = None
    cached: list[dict[str, Any]] | None = None
    cached_timestamps: list[int] | None = None
    filter_start: datetime | None = None
    merge_from: int | None = None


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
        # The RPC still returns the full metadata window. Buckets before the
        # cache filter are zerofilled and must not replace stored counts.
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
    default_cache.set(cache_key, cached, timeout=INCREMENTAL_CACHE_TTL)
    record_cache_write_size(cached, merged=bool(loaded.cached))
    result.data["data"] = final_result
    result.data["is_cached"] = bool(loaded.cached) and loaded.merge_from is not None


def record_cache_read_size(cached: Any) -> None:
    """Record the JSON size of the series read from the cache."""
    try:
        sentry_sdk.metrics.distribution(
            "events.timeseries.cache.read_bytes",
            len(json.dumps(cached).encode()),
            unit="byte",
        )
    except Exception:
        logger.exception("events.timeseries.cache.read_bytes")


def record_cache_write_size(cached: list[dict[str, Any]], merged: bool) -> None:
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
        default_cache.set(key, complete_through, timeout=INCREMENTAL_CACHE_TTL)


def read_timeseries_cache(
    *,
    enabled: bool,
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
    if not enabled:
        return loaded

    with traces.start_span("get_cache"):
        if not cache_candidate(
            request,
            dataset,
            top_events,
            comparison_delta,
            additional_queries,
        ):
            sentry_sdk.set_attribute("query.cache.invalid_reason", "non_candidate")
            sentry_sdk.set_attribute("query.cache.hit", "false")
            return loaded

        loaded.candidate = True
        state, loaded.filter_start = inspect_cached_series(
            create_cache_key(request, snuba_params, rollup), snuba_params, rollup
        )
        loaded.cache_key = state.cache_key
        loaded.cached = state.cached
        loaded.cached_timestamps = state.cached_timestamps
        loaded.merge_from = state.merge_from if loaded.filter_start is not None else None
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
            # Re-read the tail through a query filter. Leave the metadata
            # range alone so Snuba keeps the same storage tier.
            sentry_sdk.set_attribute("query.cache.hit", "true")
            sentry_sdk.set_attribute("query.cache.truncated", "by_cache")
        else:
            sentry_sdk.set_attribute("query.cache.hit", "false")
            sentry_sdk.set_attribute("query.cache.truncated", "None")
    return loaded
