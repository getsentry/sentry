"""Which series and breakdowns explain the detector's firing row?"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NamedTuple

from sentry.anomaly_detection.contracts import Metric
from sentry.anomaly_detection.inputs.measurements import (
    AGGREGATES,
    REQUEST_QUERY,
    SeriesQuery,
)
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence

FAILURE_COUNT = "failure_count()"
_COUNT = AGGREGATES[Metric.COUNT]
_FAILURE_RATE = AGGREGATES[Metric.FAILURE_RATE]
_LATENCY = AGGREGATES[Metric.P95_DURATION]


class FiringSeries(SeriesQuery, total=False):
    dimension_value: str


@dataclass(frozen=True)
class AnomalyQueries:
    series: list[FiringSeries]
    breakdowns: dict[str, SeriesQuery]

    @classmethod
    def from_evidence(cls, evidence: AnomalyEvidence) -> AnomalyQueries:
        query = evidence["series"]
        firing = FiringSeries(
            dataset=query["dataset"], aggregate=query["aggregate"], query=query["query"]
        )
        if "per" in query:
            firing["per"] = query["per"]
        group_by = query.get("group_by")
        if group_by:
            firing["group_by"] = group_by
            firing["dimension_value"] = evidence.get("dimension_value", "")
        row = query_for_row(firing)["query"]

        # Compare the firing row with its traffic, failure rate and latency.
        if firing["dataset"] == "spans":
            # For failed requests per request, the denominator selects the whole operation.
            operation = firing["per"]["query"] if "per" in firing else row
            related = [
                FiringSeries(dataset="spans", aggregate=aggregate, query=operation)
                for aggregate in (_COUNT, _FAILURE_RATE, _LATENCY)
                if "per" in firing or aggregate != firing["aggregate"]
            ]
        else:
            # Show both raw errors and errors per request.
            requests = FiringSeries(dataset="spans", aggregate=_COUNT, query=REQUEST_QUERY)
            errors = FiringSeries(dataset="errors", aggregate=_COUNT, query=row)
            if "per" not in firing:
                errors["per"] = requests
            related = [
                errors,
                requests,
                FiringSeries(dataset="spans", aggregate=_FAILURE_RATE, query=REQUEST_QUERY),
            ]

        aggregate = FAILURE_COUNT if firing["aggregate"] == _FAILURE_RATE else _COUNT
        fields = dict.fromkeys(("release", "transaction", group_by, "user.id"))
        breakdowns = {
            field: SeriesQuery(
                dataset=firing["dataset"],
                aggregate=aggregate,
                # The firing dimension itself is useful only across all rows.
                query=firing["query"] if field == group_by else row,
            )
            for field in fields
            if field is not None
        }
        return cls([firing, *related], breakdowns)

    def timeseries(self) -> dict[EventSet, set[str]]:
        """One request per set of events, including denominators and breakdown totals."""
        axes: dict[EventSet, set[str]] = defaultdict(set)
        for series in self.series:
            axes[EventSet.of(query_for_row(series))].add(series["aggregate"])
            if per := series.get("per"):
                axes[EventSet.of(per)].add(per["aggregate"])
        for query in self.breakdowns.values():
            axes[EventSet.of(query)].add(query["aggregate"])
        return axes


class EventSet(NamedTuple):
    dataset: Literal["errors", "spans"]
    query: str

    @classmethod
    def of(cls, query: SeriesQuery) -> EventSet:
        return cls(query["dataset"], query["query"])


def query_for_row(series: FiringSeries) -> SeriesQuery:
    """Select the same row in the investigation and its chart."""
    query = series["query"]
    if not (field := series.get("group_by")):
        return series
    if "dimension_value" not in series:
        raise ValueError("Grouped firing series needs a dimension")
    value = series["dimension_value"]
    if field == "issue.id":
        # Numeric search fields reject quoted values.
        condition = f"issue.id:{int(value)}"
    elif value:
        condition = build_escaped_term_filter(field, [value])
    else:
        condition = f'(!has:{field} OR {field}:"")'
    if " " in query:
        query = f"({query})"
    return SeriesQuery(
        dataset=series["dataset"],
        aggregate=series["aggregate"],
        query=f"{query} AND {condition}" if query else condition,
    )
