"""The raw numbers an anomaly's investigation starts from.

Sentry reads them before it starts the run, so the agents don't spend their first minute
requesting them. Seer turns them into the comparisons its agents read.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from concurrent.futures import Future
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from django.core.cache import cache
from django.db import connections
from pydantic import BaseModel, parse_obj_as
from rest_framework.renderers import JSONRenderer

from sentry.anomaly_detection.inputs.measurements import REQUEST_QUERY
from sentry.api.client import ApiClient
from sentry.models.organization import Organization
from sentry.service_accounts.auth import authenticate_service_account
from sentry.utils import json, metrics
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

_BASELINE = timedelta(hours=1)
_DAY = timedelta(days=1)
_CHANGE_LOOKBACK = timedelta(hours=3)
# A rolling deploy can serve the new code before it is recorded as finished.
_DEPLOY_LOOKAHEAD = timedelta(minutes=15)
_NEW_ISSUE_LOOKBACK = timedelta(minutes=30)
_INCIDENT_ROWS = 5
# Deeper, so a value ranked lower before the incident still gets its count.
_BASELINE_ROWS = 100
_PAGE = 100

_USER_FIELD = "user.id"
_BREAKDOWN_FIELDS = ("release", "transaction")
_FAILURE_AGGREGATES = ("failure_rate()", "failure_count()")


class Query(BaseModel):
    dataset: Literal["errors", "spans"]
    aggregate: str
    query: str


class Series(Query):
    """What one measured series is. With `group_by` it is that field's `dimension_value` row."""

    group_by: str | None = None
    dimension_value: str | None = None
    per: Query | None = None


class Minutes(BaseModel):
    """One aggregate for every minute from `startedAt`, each list in minute order."""

    startedAt: datetime
    valueType: str
    values: list[int | float | None]
    samples: list[int | float | None]
    # Minutes whose events are still being ingested.
    incomplete: list[bool]

    class Config:
        # Keeps a count an int and a latency a float, as the endpoint returned them.
        smart_union = True


class SeriesMeasurement(BaseModel):
    series: Series
    # Left out of the payload when it couldn't be read, like every other optional part.
    minutes: Minutes | None
    perMinutes: Minutes | None


class ValueCount(BaseModel):
    value: str | None
    count: int


class Breakdown(BaseModel):
    """The first series' events counted by one field, in the incident and the hour before."""

    field: str
    aggregate: str
    incident: list[ValueCount] | None
    baseline: list[ValueCount] | None
    incidentTotal: float | None
    baselineTotal: float | None


class DeployProject(BaseModel):
    slug: str


class Deploy(BaseModel):
    release: str
    environment: str | None
    dateFinished: str
    projects: list[DeployProject]


class LastDeploy(BaseModel):
    environment: str | None
    dateFinished: str | None


class Release(BaseModel):
    version: str
    dateCreated: str | None
    dateReleased: str | None
    deployCount: int
    lastDeploy: LastDeploy | None = None


class FlagLog(BaseModel):
    flag: str
    action: str
    createdAt: str
    createdBy: str | None
    tags: dict[str, Any]


class FlagKey(BaseModel):
    key: str
    totalValues: int | None


class NewIssue(BaseModel):
    id: str
    shortId: str | None
    title: str
    culprit: str | None
    firstSeen: str | None
    count: str
    userCount: int


class AnomalyMeasurements(BaseModel):
    organizationId: int
    # The incident is every minute from the anomaly's start to here.
    endedAt: datetime
    series: list[SeriesMeasurement]
    breakdowns: list[Breakdown]
    deploys: list[Deploy] | None
    releases: list[Release] | None
    flagLogs: list[FlagLog] | None
    # How many of the incident's errors evaluated each flag.
    flagKeys: list[FlagKey] | None
    newIssues: list[NewIssue] | None


def anomaly_measurements(
    *,
    organization: Organization,
    viewer: ViewerContext,
    project_ids: list[int],
    environment: str,
    evidence: AnomalyEvidence,
    request_id: str,
) -> dict[str, Any] | None:
    """The numbers for one trigger, or None when they can't be read.

    A task retry gets the ones already read: Seer refuses a repeated request whose input
    changed.
    """
    key = f"investigations:anomaly-measurements:{request_id}"
    if (cached := cache.get(key)) is not None:
        return cached
    credential = authenticate_service_account(viewer)
    if credential is None:
        logger.warning("investigations.anomaly_measurements.no_credential")
        return None
    principal, token = credential

    def get(path: str, params: dict[str, object]) -> Any:
        response = ApiClient().get(
            f"/organizations/{organization.slug}/{path}/", user=principal, auth=token, params=params
        )
        # The view's own objects (datetimes, lazy strings) become what an API caller gets.
        return json.loads(JSONRenderer().render(response.data))

    try:
        with metrics.timer("investigations.anomaly_measurements.duration"):
            measured = _Reader(
                get=get,
                organization_id=organization.id,
                project_ids=project_ids,
                environment=environment,
                started_at=datetime.fromisoformat(evidence["started_at"]),
                ended_at=datetime.now(UTC),
            ).read(_firing_series(evidence))
    except Exception:
        # An anomaly must be investigated even when nothing could be read up front.
        logger.exception("investigations.anomaly_measurements.failed")
        return None
    payload = json.loads(measured.json(exclude_none=True))
    cache.set(key, payload, int(_CACHE_TTL.total_seconds()))
    return payload


def _firing_series(evidence: AnomalyEvidence) -> Series:
    series = Series.parse_obj(evidence["series"])
    if series.group_by is not None:
        # A row with no value is the events that don't set the field.
        series.dimension_value = evidence.get("dimension_value", "")
    return series


def _series_to_read(firing: Series) -> list[Series]:
    """The firing series, then the usual ones to read beside it."""
    requests = Query(dataset="spans", aggregate="count()", query=REQUEST_QUERY)
    if firing.dataset == "spans":
        # A rate's own query selects only the failures, so its operation is its denominator's.
        operation = firing.per or _row_query(firing)
        return [
            firing,
            *(
                Series(dataset="spans", aggregate=aggregate, query=operation.query)
                for aggregate in ("count()", "failure_rate()", "p95(span.duration)")
                if firing.per is not None or aggregate != firing.aggregate
            ),
        ]
    errors = Series(
        dataset="errors",
        aggregate="count()",
        query=_row_query(firing).query,
        per=requests if firing.per is None else None,
    )
    return [
        firing,
        errors,
        Series(**requests.dict()),
        Series(dataset="spans", aggregate="failure_rate()", query=REQUEST_QUERY),
    ]


def _row_query(series: Series) -> Query:
    """The series' query, narrowed to its row when it is grouped."""
    query = series.query
    if series.group_by is not None:
        condition = _row_condition(series.group_by, series.dimension_value or "")
        query = f"({query}) AND {condition}" if query else condition
    return Query(dataset=series.dataset, aggregate=series.aggregate, query=query)


_BARE_VALUE = re.compile(r"[\w.@-]+")


def _row_condition(field: str, value: str) -> str:
    if value == "":
        return f'(!has:{field} OR {field}:"")'
    if _BARE_VALUE.fullmatch(value):
        # Search refuses a quoted number for a numeric field, such as issue.id.
        return f"{field}:{value}"
    # Search reads a backslash as an escape and * as a wildcard, even in quotes.
    escaped = re.sub(r'([\\*"])', r"\\\1", value)
    return f'{field}:"{escaped}"'


def _breakdown_query(firing: Series, field: str) -> Query:
    """What a breakdown counts: the series' events, or only the failed ones if it measures those."""
    # Splitting one row by its own field would show only that row.
    query = firing if field == firing.group_by else _row_query(firing)
    aggregate = "failure_count()" if firing.aggregate in _FAILURE_AGGREGATES else "count()"
    return Query(dataset=firing.dataset, aggregate=aggregate, query=query.query)


class _Events(NamedTuple):
    """The events a query measures. Every aggregate over them comes from one request."""

    dataset: Literal["errors", "spans"]
    query: str

    @classmethod
    def of(cls, query: Query) -> _Events:
        return cls(query.dataset, query.query)


class _Reader:
    def __init__(
        self,
        *,
        get: Callable[[str, dict[str, object]], Any],
        organization_id: int,
        project_ids: list[int],
        environment: str,
        started_at: datetime,
        ended_at: datetime,
    ) -> None:
        self.get = get
        self.organization_id = organization_id
        self.project_ids = project_ids
        self.environment = environment
        # Buckets are per minute, so the minute the anomaly started belongs to the incident.
        self.start = started_at.replace(second=0, microsecond=0)
        self.end = max(ended_at, self.start + timedelta(minutes=1))
        self.baseline_start = self.start - _BASELINE

    def read(self, firing: Series) -> AnomalyMeasurements:
        series = _series_to_read(firing)
        fields = list(_BREAKDOWN_FIELDS)
        for field in (firing.group_by, _USER_FIELD):
            if field is not None and field not in fields:
                fields.append(field)
        splits = {field: _breakdown_query(firing, field) for field in fields}

        aggregates: dict[_Events, set[str]] = {}
        for query in (
            *(_row_query(s) for s in series),
            *(s.per for s in series if s.per is not None),
            *splits.values(),
        ):
            aggregates.setdefault(_Events.of(query), set()).add(query.aggregate)

        deadline = time.monotonic() + _READ_TIMEOUT.total_seconds()
        pool = ContextPropagatingThreadPoolExecutor(max_workers=_MAX_WORKERS)

        def submit[**P, T](call: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> Future[T]:
            return pool.submit(lambda: _with_own_connections(call, *args, **kwargs))

        try:
            minutes = {
                events: submit(self._minutes, events, sorted(wanted))
                for events, wanted in aggregates.items()
            }
            incident = {
                field: submit(self._top, query, field, self.start, self.end, _INCIDENT_ROWS)
                for field, query in splits.items()
            }
            baseline = {
                field: submit(
                    self._top, query, field, self.baseline_start, self.start, _BASELINE_ROWS
                )
                for field, query in splits.items()
            }
            deploys = submit(self._deploys)
            releases = submit(self._releases)
            flag_logs = submit(self._flag_logs)
            flag_keys = submit(self._flag_keys)
            new_issues = submit(self._new_issues)

            measured = {
                events: _result("minutes", future, deadline) or {}
                for events, future in minutes.items()
            }

            def minutes_of(query: Query) -> Minutes | None:
                return measured[_Events.of(query)].get(query.aggregate)

            return AnomalyMeasurements(
                organizationId=self.organization_id,
                endedAt=self.end,
                series=[
                    SeriesMeasurement(
                        series=s,
                        minutes=minutes_of(_row_query(s)),
                        perMinutes=minutes_of(s.per) if s.per is not None else None,
                    )
                    for s in series
                ],
                breakdowns=[
                    Breakdown(
                        field=field,
                        aggregate=query.aggregate,
                        incident=_result("breakdown", incident[field], deadline),
                        baseline=_result("breakdown", baseline[field], deadline),
                        incidentTotal=_total(minutes_of(query), self.start, self.end),
                        baselineTotal=_total(minutes_of(query), self.baseline_start, self.start),
                    )
                    for field, query in splits.items()
                ],
                deploys=_result("deploys", deploys, deadline),
                releases=_result("releases", releases, deadline),
                flagLogs=_result("flag_logs", flag_logs, deadline),
                flagKeys=_result("flag_keys", flag_keys, deadline),
                newIssues=_result("new_issues", new_issues, deadline),
            )
        finally:
            # Doesn't wait for a hung query.
            pool.shutdown(wait=False, cancel_futures=True)

    def _minutes(self, events: _Events, aggregates: list[str]) -> dict[str, Minutes]:
        response = self.get(
            "events-timeseries",
            {
                **self._events_params(events),
                "yAxis": aggregates,
                "interval": "1m",
                **_between(self.start - _DAY, self.end),
            },
        )
        return {
            series["yAxis"]: Minutes(
                startedAt=datetime.fromtimestamp(series["values"][0]["timestamp"] / 1000, UTC),
                valueType=series["meta"]["valueType"],
                values=[point["value"] for point in series["values"]],
                samples=[point.get("sampleCount") for point in series["values"]],
                incomplete=[point["incomplete"] for point in series["values"]],
            )
            for series in response["timeSeries"]
        }

    def _top(
        self, query: Query, field: str, start: datetime, end: datetime, rows: int
    ) -> list[ValueCount]:
        response = self.get(
            "events",
            {
                **self._events_params(_Events.of(query)),
                "field": [field, query.aggregate],
                "sort": f"-{query.aggregate}",
                "per_page": rows,
                **_between(start, end),
            },
        )
        return [
            ValueCount(value=row[field], count=row[query.aggregate]) for row in response["data"]
        ]

    def _deploys(self) -> list[Deploy]:
        # In every environment: a deploy keeps the name the tool that recorded it used, which
        # can differ from the events'.
        response = self.get(
            "deploys",
            {
                "project": self.project_ids,
                "per_page": _PAGE,
                **_between(
                    self.start - _CHANGE_LOOKBACK, min(self.end, self.start + _DEPLOY_LOOKAHEAD)
                ),
            },
        )
        return parse_obj_as(list[Deploy], response)

    def _releases(self) -> list[Release]:
        # The newest page: the list's dates go by creation, and a release can ship days later.
        response = self.get(
            "releases",
            {"project": self.project_ids, "environment": [self.environment], "per_page": _PAGE},
        )
        return parse_obj_as(list[Release], response)

    def _flag_logs(self) -> list[FlagLog]:
        # Organization-wide, so it takes no project or environment.
        response = self.get(
            "flags/logs", {"per_page": _PAGE, **_between(self.start - _CHANGE_LOOKBACK, self.end)}
        )
        return parse_obj_as(list[FlagLog], response["data"])

    def _flag_keys(self) -> list[FlagKey]:
        response = self.get(
            "tags",
            {
                "project": self.project_ids,
                "environment": [self.environment],
                "dataset": "events",
                "useFlagsBackend": "1",
                **_between(self.start, self.end),
            },
        )
        return parse_obj_as(list[FlagKey], response)

    def _new_issues(self) -> list[NewIssue]:
        since = self.start - _NEW_ISSUE_LOOKBACK
        response = self.get(
            "issues",
            {
                "project": self.project_ids,
                "environment": [self.environment],
                "query": f"firstSeen:>={_iso(since)}",
                "limit": 10,
                **_between(since, self.end),
            },
        )
        return parse_obj_as(list[NewIssue], response)

    def _events_params(self, events: _Events) -> dict[str, object]:
        query = events.query
        if not self.environment:
            untagged = '(!has:environment OR environment:"")'
            query = f"{untagged} AND ({query})" if query else untagged
        params: dict[str, object] = {
            "dataset": events.dataset,
            "project": self.project_ids,
            "query": query,
        }
        if self.environment:
            params["environment"] = [self.environment]
        if events.dataset == "spans":
            # By default Sentry may answer from a fraction of the stored spans.
            params["sampling"] = "HIGHEST_ACCURACY"
        return params


def _with_own_connections[**P, T](call: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    try:
        return call(*args, **kwargs)
    finally:
        # Django opens connections per thread and only closes the request thread's.
        connections.close_all()


def _result[T](part: str, future: Future[T], deadline: float) -> T | None:
    try:
        return future.result(timeout=max(0.0, deadline - time.monotonic()))
    except Exception:
        # The investigation still starts, and its agents can read this part themselves.
        logger.warning(
            "investigations.anomaly_measurements.failed", extra={"part": part}, exc_info=True
        )
        metrics.incr(
            "investigations.anomaly_measurements.failed", tags={"part": part}, sample_rate=1
        )
        return None


def _total(minutes: Minutes | None, since: datetime, until: datetime) -> float | None:
    if minutes is None:
        return None
    first = (since - minutes.startedAt) // timedelta(minutes=1)
    last = -((minutes.startedAt - until) // timedelta(minutes=1))
    return sum(value or 0 for value in minutes.values[max(first, 0) : max(last, 0)])


def _between(start: datetime, end: datetime) -> dict[str, object]:
    return {"start": _iso(start), "end": _iso(end)}


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
