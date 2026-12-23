"""Read the same organization endpoints available to the investigation's service account."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import current_thread, main_thread
from types import FrameType
from typing import Any

import msgspec
from rest_framework.renderers import JSONRenderer

from sentry.anomaly_detection.contracts import as_minute
from sentry.anomaly_detection.inputs.measurements import SeriesQuery
from sentry.api.client import ApiClient, ApiError
from sentry.auth.services.auth import AuthenticatedToken
from sentry.seer.anomaly_context.queries import EventSet
from sentry.seer.anomaly_context.types import MinuteReadings, Reading, ValueCount
from sentry.seer.anomaly_context.windows import AnomalyWindows, Period
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.taskworker.timeout import timeout_alarm
from sentry.utils import json, metrics

logger = logging.getLogger(__name__)

# Leave the second half of the task's 60s deadline for starting the workflow.
_READ_TIMEOUT = 30


@dataclass
class SentryReader:
    organization_slug: str
    principal: ServiceAccountPrincipal
    token: AuthenticatedToken
    project_ids: list[int]
    environment: str
    windows: AnomalyWindows
    aggregates: dict[EventSet, set[str]]
    _deadline: float = field(default_factory=lambda: time.monotonic() + _READ_TIMEOUT, init=False)
    _series: dict[EventSet, dict[str, MinuteReadings] | Exception] = field(
        default_factory=dict, init=False
    )

    def minutes(self, query: SeriesQuery) -> MinuteReadings:
        """A series, its denominator and several breakdowns can share one API response."""
        events = EventSet.of(query)
        if events not in self._series:
            try:
                self._series[events] = self._timeseries(events)
            except Exception as error:
                # A failed read also applies to every part using these events.
                self._series[events] = error
        series = self._series[events]
        if isinstance(series, Exception):
            raise series
        return series[query["aggregate"]]

    def _timeseries(self, events: EventSet) -> dict[str, MinuteReadings]:
        response = self.get(
            "events-timeseries",
            {
                **self._events_params(events),
                "yAxis": sorted(self.aggregates[events]),
                "interval": "1m",
                **self.windows.timeseries.params(),
            },
        )
        return {
            series.yAxis: series.readings()
            for series in msgspec.convert(response["timeSeries"], type=list[_TimeSeries])
        }

    def top_values(
        self, field: str, query: SeriesQuery, period: Period, rows: int
    ) -> list[ValueCount]:
        aggregate = query["aggregate"]
        response = self.get(
            "events",
            {
                **self._events_params(EventSet.of(query)),
                "field": [field, aggregate],
                "sort": f"-{aggregate}",
                "per_page": rows,
                **period.params(),
            },
        )
        return [ValueCount(_scalar(row[field]), int(row[aggregate])) for row in response["data"]]

    def scope(self) -> dict[str, object]:
        return {"project": self.project_ids, "environment": [self.environment]}

    def _events_params(self, events: EventSet) -> dict[str, object]:
        params: dict[str, object] = {
            "dataset": events.dataset,
            "project": self.project_ids,
            "query": events.query,
        }
        if self.environment:
            params["environment"] = [self.environment]
        else:
            untagged = '(!has:environment OR environment:"")'
            params["query"] = f"{untagged} AND ({events.query})" if events.query else untagged
        if events.dataset == "spans":
            # By default Sentry may answer from a fraction of the stored spans.
            params["sampling"] = "HIGHEST_ACCURACY"
        return params

    def get(self, path: str, params: dict[str, object]) -> Any:
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Anomaly context read budget exhausted")
        # Task workers use the main thread. Outside a worker, signals aren't available.
        if current_thread() is main_thread():
            with timeout_alarm(remaining, _read_timeout):
                return self._request(path, params)
        return self._request(path, params)

    def _request(self, path: str, params: dict[str, object]) -> Any:
        response = ApiClient().get(
            f"/organizations/{self.organization_slug}/{path}/",
            user=self.principal,
            auth=self.token,
            params=params,
        )
        # Render datetimes and lazy strings just as the API does for Seer.
        return json.loads(JSONRenderer().render(response.data))


class _Point(msgspec.Struct):
    timestamp: float
    value: float | None
    sampleCount: float | None = None
    incomplete: bool = False


class _SeriesMeta(msgspec.Struct):
    valueType: str
    interval: float


class _TimeSeries(msgspec.Struct):
    yAxis: str
    values: list[_Point]
    meta: _SeriesMeta

    def readings(self) -> MinuteReadings:
        if self.meta.interval != 60_000:
            raise ValueError("Expected one-minute buckets")
        readings = {}
        for point in self.values:
            at = as_minute(datetime.fromtimestamp(point.timestamp / 1000, UTC))
            # A latency or rate over a minute with no events comes back as 0.
            unmeasured = point.sampleCount == 0 and self.meta.valueType != "integer"
            readings[at] = Reading(
                None if unmeasured else point.value, point.sampleCount, point.incomplete
            )
        return readings


def _read_timeout(signum: int, frame: FrameType | None) -> None:
    raise TimeoutError("Anomaly context read budget exhausted")


def _scalar(value: Any) -> str | int | float | None:
    """An array field, such as error.type, comes back as a list."""
    return ", ".join(map(str, value)) if isinstance(value, list) else value


def read_error(part: str, error: Exception) -> str:
    # Keep exception details in Sentry. Seer only needs to know which read to retry.
    logger.warning("seer.anomaly_context.part_failed", extra={"part": part}, exc_info=True)
    metrics.incr("seer.anomaly_context.part_failed", tags={"part": part}, sample_rate=1)
    if isinstance(error, ApiError):
        return f"ApiError (HTTP {error.status_code})"
    return type(error).__name__
