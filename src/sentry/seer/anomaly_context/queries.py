"""Which series and breakdowns to read for an anomaly."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal, NamedTuple

from sentry.anomaly_detection.inputs.measurements import REQUEST_QUERY, SeriesQuery
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.seer.anomaly_context.types import MeasuredSeries

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence

_BREAKDOWN_FIELDS = ("release", "transaction")
_USER_FIELD = "user.id"
FAILURE_COUNT = "failure_count()"
_FAILURE_AGGREGATES = ("failure_rate()", FAILURE_COUNT)
_BARE_VALUE = re.compile(r"[\w.@-]+")


class EventSet(NamedTuple):
    """The events a query measures. One request reads every aggregate over them."""

    dataset: Literal["errors", "spans"]
    query: str

    @classmethod
    def of(cls, query: SeriesQuery) -> EventSet:
        return cls(query["dataset"], query["query"])


def firing_series(evidence: AnomalyEvidence) -> MeasuredSeries:
    query = evidence["series"]
    series = MeasuredSeries(
        dataset=query["dataset"], aggregate=query["aggregate"], query=query["query"]
    )
    if "group_by" in query:
        series["group_by"] = query["group_by"]
        series["dimension_value"] = evidence.get("dimension_value", "")
    if "per" in query:
        series["per"] = query["per"]
    return series


def series_to_compare(firing: MeasuredSeries) -> list[MeasuredSeries]:
    """The firing series, then the volume, failures and latency to read beside it."""
    if firing["dataset"] == "spans":
        # A rate's own query selects only the failures, so its operation is its denominator's.
        operation = firing["per"] if "per" in firing else row_query(firing)
        return [
            firing,
            *(
                MeasuredSeries(dataset="spans", aggregate=aggregate, query=operation["query"])
                for aggregate in ("count()", "failure_rate()", "p95(span.duration)")
                if "per" in firing or aggregate != firing["aggregate"]
            ),
        ]
    errors = MeasuredSeries(dataset="errors", aggregate="count()", query=row_query(firing)["query"])
    if "per" not in firing:
        errors["per"] = SeriesQuery(dataset="spans", aggregate="count()", query=REQUEST_QUERY)
    return [
        firing,
        errors,
        MeasuredSeries(dataset="spans", aggregate="count()", query=REQUEST_QUERY),
        MeasuredSeries(dataset="spans", aggregate="failure_rate()", query=REQUEST_QUERY),
    ]


def breakdowns_to_read(firing: MeasuredSeries) -> dict[str, SeriesQuery]:
    """What to count by each field: the firing series' events, or its failures if it measures those."""
    group_by = firing.get("group_by")
    aggregate = FAILURE_COUNT if firing["aggregate"] in _FAILURE_AGGREGATES else "count()"
    fields = dict.fromkeys((*_BREAKDOWN_FIELDS, group_by, _USER_FIELD))
    return {
        field: SeriesQuery(
            dataset=firing["dataset"],
            aggregate=aggregate,
            # Splitting one row by its own field would show only that row.
            query=firing["query"] if field == group_by else row_query(firing)["query"],
        )
        for field in fields
        if field is not None
    }


def row_query(series: MeasuredSeries) -> SeriesQuery:
    """The series' query, narrowed to its row when it is grouped."""
    query = series["query"]
    if "group_by" in series:
        condition = _row_condition(series["group_by"], series.get("dimension_value", ""))
        query = f"({query}) AND {condition}" if query else condition
    return SeriesQuery(dataset=series["dataset"], aggregate=series["aggregate"], query=query)


def _row_condition(field: str, value: str) -> str:
    if value == "":
        return f'(!has:{field} OR {field}:"")'
    if _BARE_VALUE.fullmatch(value):
        # Search refuses a quoted number for a numeric field, such as issue.id.
        return f"{field}:{value}"
    return build_escaped_term_filter(field, [value])


def label(series: MeasuredSeries) -> str:
    text = f"{series['aggregate']} where {row_query(series)['query'] or 'all events'}"
    if "per" in series:
        per = series["per"]
        text += f", per {per['aggregate']} where {per['query'] or 'all events'}"
    return text
