"""Choose which series and event breakdowns to measure from the detector's evidence."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple, TypedDict

from sentry.anomaly_detection.contracts import Metric
from sentry.anomaly_detection.inputs.measurements import (
    AGGREGATES,
    REQUEST_QUERY,
    FiringSeries,
    InventoryDataset,
    SeriesQuery,
)

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence

FAILURE_COUNT = "failure_count()"
_COUNT = AGGREGATES[Metric.COUNT]
_FAILURE_RATE = AGGREGATES[Metric.FAILURE_RATE]
_LATENCY = AGGREGATES[Metric.P95_DURATION]
MEDIAN_DURATION = "p50(span.duration)"


@dataclass(frozen=True)
class ContextQueries:
    """The series to compare, starting with the firing one, and the fields to break it down by."""

    series: list[FiringSeries]
    breakdowns: dict[str, FiringSeries]

    @classmethod
    def from_evidence(cls, evidence: AnomalyEvidence) -> ContextQueries:
        query = evidence["series"]
        group_by = query.get("group_by")
        dimension = (group_by, evidence.get("dimension_value", "")) if group_by else None
        row = EventSet(query["dataset"], query["query"], dimension)
        firing = row.series(query["aggregate"])
        per = query.get("per")
        if per:
            firing["per"] = per

        if row.dataset == "spans":
            # A rate's denominator covers the whole operation, not only its failures.
            operation = EventSet.from_series(per) if per else row
            related = [
                operation.series(aggregate)
                for aggregate in (_COUNT, _FAILURE_RATE, _LATENCY, MEDIAN_DURATION)
                if per or aggregate != firing["aggregate"]
            ]
        else:
            # More errors can just mean more traffic, so compare them with the project's requests.
            requests = EventSet("spans", REQUEST_QUERY)
            errors = row.series(_COUNT)
            if not per:
                errors["per"] = requests.series(_COUNT)
            related = [errors, requests.series(_COUNT), requests.series(_FAILURE_RATE)]
            if firing["aggregate"] != _COUNT:
                # Also count the errors, e.g. 40 affected users could be 40 errors or 4,000.
                related.append(row.series(_COUNT))
        if group_by:
            # Also measure it ungrouped, e.g. all endpoints when only GET /checkout fired.
            related.append(row._replace(dimension=None).series(firing["aggregate"]))

        aggregate = FAILURE_COUNT if firing["aggregate"] == _FAILURE_RATE else _COUNT
        breakdowns = {
            field: row.series(aggregate) for field in ("release", "transaction", "user.id")
        }
        if group_by:
            # The firing dimension itself is useful only across all rows.
            breakdowns[group_by] = row._replace(dimension=None).series(aggregate)
        return cls([firing, *related], breakdowns)

    def aggregates_by_event_set(self) -> dict[EventSet, set[str]]:
        """Group the aggregates that can share a Snuba query."""
        axes: dict[EventSet, set[str]] = defaultdict(set)
        for series in self.series:
            axes[EventSet.from_series(series)].add(series["aggregate"])
            if per := series.get("per"):
                axes[EventSet.from_series(per)].add(per["aggregate"])
        for query in self.breakdowns.values():
            axes[EventSet.from_series(query)].add(query["aggregate"])
        return axes


class ExcludedValue(TypedDict):
    """One value of a field whose events a series leaves out."""

    field: str
    value: str


class EventSet(NamedTuple):
    """The events a query selects, whatever we measure over them."""

    dataset: InventoryDataset
    query: str
    dimension: tuple[str, str] | None = None
    without: tuple[str, str] | None = None

    @classmethod
    def from_series(cls, query: SeriesQuery) -> EventSet:
        dimension = None
        if field := query.get("group_by"):
            value = query.get("dimension_value")
            if not isinstance(value, str):
                raise ValueError("Grouped firing series needs a dimension")
            dimension = field, value
        return cls(query["dataset"], query["query"], dimension)

    def series(self, aggregate: str) -> FiringSeries:
        result = FiringSeries(dataset=self.dataset, query=self.query, aggregate=aggregate)
        if self.dimension:
            result["group_by"], result["dimension_value"] = self.dimension
        return result
