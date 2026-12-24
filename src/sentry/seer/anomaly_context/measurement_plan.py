"""Choose which series and event breakdowns to measure from the detector's evidence.

For example, a spike in one endpoint's failure rate also calls for its traffic
and latency. The release breakdown covers that endpoint, while the transaction
breakdown compares failures across all endpoints.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from sentry.anomaly_detection.contracts import Metric
from sentry.anomaly_detection.inputs.measurements import (
    AGGREGATES,
    REQUEST_QUERY,
    InventoryDataset,
    SeriesQuery,
)
from sentry.seer.anomaly_context.seer_payload import ContextSeries

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence

FAILURE_COUNT = "failure_count()"
_COUNT = AGGREGATES[Metric.COUNT]
_FAILURE_RATE = AGGREGATES[Metric.FAILURE_RATE]
_LATENCY = AGGREGATES[Metric.P95_DURATION]


@dataclass(frozen=True)
class MeasurementPlan:
    series: list[ContextSeries]
    breakdowns: dict[str, ContextSeries]

    @classmethod
    def from_evidence(cls, evidence: AnomalyEvidence) -> MeasurementPlan:
        query = evidence["series"]
        group_by = query.get("group_by")
        dimension = (group_by, evidence.get("dimension_value", "")) if group_by else None
        row = EventSet(query["dataset"], query["query"], dimension)
        firing = row.series(query["aggregate"])
        per = query.get("per")
        if per:
            firing["per"] = per

        if row.dataset == "spans":
            # For failed requests per request, compare with traffic for the whole operation.
            operation = EventSet.from_series(per) if per else row
            related = [
                operation.series(aggregate)
                for aggregate in (_COUNT, _FAILURE_RATE, _LATENCY)
                if per or aggregate != firing["aggregate"]
            ]
        else:
            # Show both raw errors and errors per request.
            requests = EventSet("spans", REQUEST_QUERY)
            errors = row.series(_COUNT)
            if not per:
                errors["per"] = requests.series(_COUNT)
            related = [errors, requests.series(_COUNT), requests.series(_FAILURE_RATE)]

        return cls.for_series([firing, *related], ["release", "transaction", "user.id"])

    @classmethod
    def for_series(cls, series: list[ContextSeries], fields: Sequence[str]) -> MeasurementPlan:
        """Break down the first series, including its grouping field across all rows."""
        firing = series[0]
        row = EventSet.from_series(firing)
        aggregate = FAILURE_COUNT if firing["aggregate"] == _FAILURE_RATE else _COUNT
        breakdowns = {field: row.series(aggregate) for field in fields}
        if group_by := firing.get("group_by"):
            breakdowns[group_by] = row._replace(dimension=None).series(aggregate)
        return cls(series, breakdowns)

    def aggregates_by_event_set(self) -> dict[EventSet, set[str]]:
        """Group metrics, rate denominators and breakdown totals that can share a Snuba query."""
        axes: dict[EventSet, set[str]] = defaultdict(set)
        for series in self.series:
            axes[EventSet.from_series(series)].add(series["aggregate"])
            if per := series.get("per"):
                axes[EventSet.from_series(per)].add(per["aggregate"])
        for query in self.breakdowns.values():
            axes[EventSet.from_series(query)].add(query["aggregate"])
        return axes


class EventSet(NamedTuple):
    """The events a query selects, independent of which metric we compute over them."""

    dataset: InventoryDataset
    query: str
    dimension: tuple[str, str] | None = None

    @classmethod
    def from_series(cls, query: SeriesQuery) -> EventSet:
        dimension = None
        if field := query.get("group_by"):
            value = query.get("dimension_value")
            if not isinstance(value, str):
                raise ValueError("Grouped firing series needs a dimension")
            dimension = field, value
        return cls(query["dataset"], query["query"], dimension)

    def series(self, aggregate: str) -> ContextSeries:
        result = ContextSeries(dataset=self.dataset, query=self.query, aggregate=aggregate)
        if self.dimension:
            result["group_by"], result["dimension_value"] = self.dimension
        return result
