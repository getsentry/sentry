"""Reads what an anomaly's context is made of from Sentry's own API endpoints."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, parse_obj_as
from rest_framework.renderers import JSONRenderer

from sentry.anomaly_detection.contracts import as_minute
from sentry.anomaly_detection.evaluation.series import MinuteSeries
from sentry.anomaly_detection.inputs.measurements import SeriesQuery
from sentry.api.client import ApiClient
from sentry.models.organization import Organization
from sentry.seer.anomaly_context.breakdown import ValueCount
from sentry.seer.anomaly_context.changes import (
    PAGE,
    Deploy,
    FlagLog,
    Issue,
    Release,
)
from sentry.seer.anomaly_context.queries import EventSet
from sentry.seer.anomaly_context.windows import (
    AnomalyWindows,
    MinuteReadings,
    Period,
    iso,
)
from sentry.service_accounts.auth import authenticate_service_account
from sentry.utils import json
from sentry.viewer_context import ViewerContext

_NEW_ISSUES = 10

type Get = Callable[[str, dict[str, object]], Any]


class _Point(BaseModel):
    timestamp: float
    value: int | float | None
    sampleCount: int | float | None = None
    incomplete: bool = False

    class Config:
        # Keeps a count an int and a latency a float, as the endpoint returned them.
        smart_union = True


class _SeriesMeta(BaseModel):
    valueType: str


class _TimeSeries(BaseModel):
    yAxis: str
    values: list[_Point]
    meta: _SeriesMeta


class _FlagKey(BaseModel):
    key: str
    totalValues: int | None


def api_get(organization: Organization, viewer: ViewerContext) -> Get | None:
    """GETs the organization's endpoints as the viewer, or None when it has no credential."""
    credential = authenticate_service_account(viewer)
    if credential is None:
        return None
    principal, token = credential

    def get(path: str, params: dict[str, object]) -> Any:
        response = ApiClient().get(
            f"/organizations/{organization.slug}/{path}/", user=principal, auth=token, params=params
        )
        # The view's own objects (datetimes, lazy strings) become what an API caller gets.
        return json.loads(JSONRenderer().render(response.data))

    return get


@dataclass(frozen=True)
class SentryReader:
    get: Get
    project_ids: list[int]
    environment: str  # Empty means events with no environment, never all environments.
    windows: AnomalyWindows

    def minutes(self, events: EventSet, aggregates: Sequence[str]) -> dict[str, MinuteReadings]:
        """Each aggregate from a day before the start to the incident's end."""
        whole = Period(self.windows.preceding_day.start, self.windows.incident.end)
        response = self.get(
            "events-timeseries",
            {
                **self._events_params(events),
                "yAxis": aggregates,
                "interval": "1m",
                **_between(whole),
            },
        )
        series = {s.yAxis: s for s in parse_obj_as(list[_TimeSeries], response["timeSeries"])}
        return {aggregate: _readings(series[aggregate]) for aggregate in aggregates}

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
                **_between(period),
            },
        )
        return [ValueCount(_scalar(row[field]), int(row[aggregate])) for row in response["data"]]

    def deploys(self) -> list[Deploy]:
        # In every environment: a deploy keeps the name the tool that recorded it used, which
        # can differ from the events'.
        response = self.get(
            "deploys",
            {"project": self.project_ids, "per_page": PAGE, **_between(self.windows.deploys)},
        )
        return parse_obj_as(list[Deploy], response)

    def releases(self) -> list[Release]:
        # The newest page: the list's dates go by creation, and a release can ship days later.
        response = self.get("releases", {**self._scope(), "per_page": PAGE})
        return parse_obj_as(list[Release], response)

    def flag_logs(self) -> list[FlagLog]:
        # Organization-wide, so it takes no project or environment.
        response = self.get("flags/logs", {"per_page": PAGE, **_between(self.windows.changes)})
        return parse_obj_as(list[FlagLog], response["data"])

    def errors_by_flag(self) -> dict[str, int]:
        """How many of the incident's errors evaluated each flag."""
        response = self.get(
            "tags",
            {
                **self._scope(),
                "dataset": "events",
                "useFlagsBackend": "1",
                **_between(self.windows.incident),
            },
        )
        keys = parse_obj_as(list[_FlagKey], response)
        return {key.key: key.totalValues for key in keys if key.totalValues is not None}

    def new_issues(self) -> list[Issue]:
        period = self.windows.new_issues
        response = self.get(
            "issues",
            {
                **self._scope(),
                "query": f"firstSeen:>={iso(period.start)}",
                "limit": _NEW_ISSUES,
                **_between(period),
            },
        )
        return parse_obj_as(list[Issue], response)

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


def _readings(series: _TimeSeries) -> MinuteReadings:
    values: MinuteSeries = {}
    samples: MinuteSeries = {}
    incomplete = set()
    for point in series.values:
        at = as_minute(datetime.fromtimestamp(point.timestamp / 1000, UTC))
        # A latency or rate over a minute with no events comes back as 0.
        unmeasured = point.sampleCount == 0 and series.meta.valueType != "integer"
        values[at] = None if unmeasured else point.value
        samples[at] = point.sampleCount
        if point.incomplete:
            incomplete.add(at)
    return MinuteReadings(values, samples, frozenset(incomplete))


def _scalar(value: Any) -> str | int | float | None:
    """An array field, such as error.type, comes back as a list."""
    return ", ".join(map(str, value)) if isinstance(value, list) else value


def _between(period: Period) -> dict[str, object]:
    return {"start": iso(period.start), "end": iso(period.end)}
