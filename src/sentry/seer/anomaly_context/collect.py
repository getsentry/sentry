"""Collects the numbers an anomaly's investigation starts from.

Sentry reads them before it starts the run, so the agents don't each spend their first minute
requesting the same ones.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import Future
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from django.core.cache import cache
from django.db import connections

from sentry.anomaly_detection.inputs.measurements import SeriesQuery
from sentry.models.organization import Organization
from sentry.seer.anomaly_context.breakdown import (
    BASELINE_ROWS,
    INCIDENT_ROWS,
    break_down,
    failed_breakdown,
)
from sentry.seer.anomaly_context.changes import (
    deploys_lookup,
    failed_lookup,
    flags_lookup,
    new_issues_lookup,
    releases_lookup,
)
from sentry.seer.anomaly_context.comparison import compare, failed_comparison
from sentry.seer.anomaly_context.queries import (
    EventSet,
    breakdowns_to_read,
    firing_series,
    label,
    row_query,
    series_to_compare,
)
from sentry.seer.anomaly_context.reader import SentryReader, api_get
from sentry.seer.anomaly_context.types import (
    AnomalyContext,
    Breakdown,
    Lookup,
    LookupName,
    MeasuredSeries,
    SeriesComparison,
)
from sentry.seer.anomaly_context.windows import AnomalyWindows, MinuteReadings, iso
from sentry.utils import metrics
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor
from sentry.viewer_context import ViewerContext

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence

logger = logging.getLogger(__name__)

_MAX_WORKERS = 10
# Well inside the task's 60s deadline: the run must start even when a query hangs.
_READ_TIMEOUT = timedelta(seconds=30)
# Outlives the task's retries, which must send Seer the same input.
_CACHE_TTL = timedelta(hours=1)
_ERROR_CHARS = 300


def collect_anomaly_context(
    *,
    organization: Organization,
    viewer: ViewerContext,
    project_ids: list[int],
    environment: str,
    evidence: AnomalyEvidence,
    request_id: str,
) -> AnomalyContext | None:
    """The context for one trigger, or None when nothing can be read.

    A task retry gets the one already collected: Seer refuses a repeated request whose input
    changed.
    """
    key = f"seer:anomaly-context:{request_id}"
    if (cached := cache.get(key)) is not None:
        return cached
    try:
        get = api_get(organization, viewer)
        if get is None:
            logger.warning("seer.anomaly_context.no_credential")
            return None
        windows = AnomalyWindows.of(
            datetime.fromisoformat(evidence["started_at"]), now=datetime.now(UTC)
        )
        reader = SentryReader(get, project_ids, environment, windows)
        with metrics.timer("seer.anomaly_context.duration"):
            context = _collect(reader, firing_series(evidence), organization.id)
    except Exception:
        # An anomaly must be investigated even when nothing could be read up front.
        logger.exception("seer.anomaly_context.failed")
        return None
    cache.set(key, context, int(_CACHE_TTL.total_seconds()))
    return context


def _collect(reader: SentryReader, firing: MeasuredSeries, organization_id: int) -> AnomalyContext:
    windows = reader.windows
    series = series_to_compare(firing)
    splits = breakdowns_to_read(firing)
    aggregates: dict[EventSet, set[str]] = defaultdict(set)
    for query in (
        *(row_query(s) for s in series),
        *(s["per"] for s in series if "per" in s),
        *splits.values(),
    ):
        aggregates[EventSet.of(query)].add(query["aggregate"])

    pool = ContextPropagatingThreadPoolExecutor(max_workers=_MAX_WORKERS)
    deadline = time.monotonic() + _READ_TIMEOUT.total_seconds()

    def start[**P, T](read: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> Future[T]:
        return pool.submit(lambda: _with_own_connections(read, *args, **kwargs))

    def wait[T](read: Future[T]) -> T:
        return read.result(timeout=max(0.0, deadline - time.monotonic()))

    try:
        minutes = {
            events: start(reader.minutes, events, sorted(wanted))
            for events, wanted in aggregates.items()
        }
        incident_values = {
            field: start(reader.top_values, field, query, windows.incident, INCIDENT_ROWS)
            for field, query in splits.items()
        }
        baseline_values = {
            field: start(reader.top_values, field, query, windows.hour_before, BASELINE_ROWS)
            for field, query in splits.items()
        }
        deploys = start(reader.deploys)
        releases = start(reader.releases)
        flag_logs = start(reader.flag_logs)
        errors_by_flag = start(reader.errors_by_flag)
        new_issues = start(reader.new_issues)

        def readings_of(query: SeriesQuery) -> MinuteReadings:
            return wait(minutes[EventSet.of(query)])[query["aggregate"]]

        def comparison(s: MeasuredSeries) -> SeriesComparison:
            return _part(
                "series",
                lambda: compare(
                    s,
                    readings_of(row_query(s)),
                    readings_of(s["per"]) if "per" in s else None,
                    windows,
                    label=label(s),
                ),
                failed=lambda error: failed_comparison(s, error),
            )

        def breakdown(field: str, query: SeriesQuery) -> Breakdown:
            return _part(
                "breakdown",
                lambda: break_down(
                    field,
                    query["aggregate"],
                    incident=wait(incident_values[field]),
                    baseline=wait(baseline_values[field]),
                    readings=readings_of(query),
                    windows=windows,
                ),
                failed=lambda error: failed_breakdown(field, error),
            )

        def lookup(name: LookupName, build: Callable[[], Lookup]) -> Lookup:
            return _part(name, build, failed=lambda error: failed_lookup(name, error))

        def flags() -> Lookup:
            counts = _part("errors_by_flag", lambda: wait(errors_by_flag), failed=lambda _: {})
            return flags_lookup(wait(flag_logs), counts, reader.environment)

        return AnomalyContext(
            organization_id_or_slug=str(organization_id),
            incident_start=iso(windows.incident.start),
            incident_end=iso(windows.incident.end),
            baseline_start=iso(windows.hour_before.start),
            series=[comparison(s) for s in series],
            lookups=[
                lookup(
                    "deploys",
                    lambda: deploys_lookup(wait(deploys), windows, reader.environment),
                ),
                lookup(
                    "releases",
                    lambda: releases_lookup(wait(releases), windows, reader.environment),
                ),
                lookup("feature_flags", flags),
                lookup("new_issues", lambda: new_issues_lookup(wait(new_issues))),
            ],
            breakdowns=[breakdown(field, query) for field, query in splits.items()],
        )
    finally:
        # Doesn't wait for a hung query.
        pool.shutdown(wait=False, cancel_futures=True)


def _part[T](name: str, build: Callable[[], T], *, failed: Callable[[str], T]) -> T:
    """One part of the context. The agents read a failed one themselves."""
    try:
        return build()
    except Exception as error:
        logger.warning("seer.anomaly_context.part_failed", extra={"part": name}, exc_info=True)
        metrics.incr("seer.anomaly_context.part_failed", tags={"part": name}, sample_rate=1)
        return failed(f"{type(error).__name__}: {error}"[:_ERROR_CHARS])


def _with_own_connections[**P, T](read: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    try:
        return read(*args, **kwargs)
    finally:
        # Django opens connections per thread and only closes the request thread's.
        connections.close_all()
