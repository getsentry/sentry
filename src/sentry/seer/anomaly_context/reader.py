"""Read as the detector's service account through Sentry's in-process Django views.

Each view checks its own scopes (telemetry, releases, issues or organization data).
The permission to start an investigation alone doesn't grant access to all of them.
"""

from __future__ import annotations

import logging
import time
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import current_thread, main_thread
from types import FrameType
from typing import TYPE_CHECKING, Any

from sentry.anomaly_detection.contracts import as_minute
from sentry.anomaly_detection.inputs.measurements import SeriesQuery
from sentry.api.client import ApiError, client
from sentry.auth.services.auth import AuthenticatedToken
from sentry.seer.anomaly_context.queries import EventSet
from sentry.seer.anomaly_context.types import MinuteReadings, Reading, ValueCount
from sentry.seer.anomaly_context.windows import AnomalyWindows, Period, iso
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.taskworker.timeout import timeout_alarm
from sentry.utils import metrics

if TYPE_CHECKING:
    from sentry.api.endpoints.organization_events import EventsApiResponse
    from sentry.api.endpoints.timeseries import StatsResponse, TimeSeries
    from sentry.api.serializers.models.deploy import OrganizationDeploySerializerResponse
    from sentry.api.serializers.models.group_stream import StreamGroupSerializerSnubaResponse
    from sentry.api.serializers.types import ReleaseSerializerResponse
    from sentry.flags.endpoints.logs import FlagAuditLogModelSerializerResponse
    from sentry.tagstore.types import TagKeySerializerResponse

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
        response: StatsResponse = self._get(
            "events-timeseries",
            {
                **self._events_params(events),
                "yAxis": sorted(self.aggregates[events]),
                "interval": "1m",
                **self.windows.timeseries.params(),
            },
        )
        return {series["yAxis"]: _readings(series) for series in response["timeSeries"]}

    def top_values(
        self, field: str, query: SeriesQuery, period: Period, rows: int
    ) -> list[ValueCount]:
        aggregate = query["aggregate"]
        response: EventsApiResponse = self._get(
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

    def deploys(self, limit: int) -> list[OrganizationDeploySerializerResponse]:
        # Deploy tools may use a different environment name from events.
        return self._get(
            "deploys",
            {"project": self.project_ids, "per_page": limit, **self.windows.deploys.params()},
        )

    def releases(self, limit: int) -> list[ReleaseSerializerResponse]:
        # Filtering by creation date would miss releases that shipped days later.
        return self._get("releases", {**self._scope(), "per_page": limit})

    def flag_changes(self, limit: int) -> list[FlagAuditLogModelSerializerResponse]:
        return self._get("flags/logs", {"per_page": limit, **self.windows.changes.params()})["data"]

    def flag_counts(self) -> list[TagKeySerializerResponse]:
        return self._get(
            "tags",
            {
                **self._scope(),
                "dataset": "events",
                "useFlagsBackend": "1",
                **self.windows.incident.params(),
            },
        )

    def new_issues(self, limit: int) -> list[StreamGroupSerializerSnubaResponse]:
        period = self.windows.new_issues
        return self._get(
            "issues",
            {
                **self._scope(),
                "query": f"firstSeen:>={iso(period.start)}",
                "limit": limit,
                **period.params(),
            },
        )

    def _scope(self) -> dict[str, object]:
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

    def _get(self, path: str, params: dict[str, object]) -> Any:
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Anomaly context read budget exhausted")
        # Only the task worker's main thread can interrupt an in-flight read.
        alarm = (
            timeout_alarm(remaining, _read_timeout)
            if current_thread() is main_thread()
            else nullcontext()
        )
        with alarm:
            return client.get(
                f"/organizations/{self.organization_slug}/{path}/",
                user=self.principal,
                auth=self.token,
                params=params,
            ).data


def _readings(series: TimeSeries) -> MinuteReadings:
    if series["meta"]["interval"] != 60_000:
        raise ValueError("Expected one-minute buckets")
    readings = {}
    for point in series["values"]:
        at = as_minute(datetime.fromtimestamp(point["timestamp"] / 1000, UTC))
        samples = point.get("sampleCount")
        # A latency or rate over a minute with no events comes back as 0.
        unmeasured = samples == 0 and series["meta"]["valueType"] != "integer"
        readings[at] = Reading(None if unmeasured else point["value"], samples, point["incomplete"])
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
