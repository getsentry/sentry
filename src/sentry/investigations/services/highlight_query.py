from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.snuba.dataset import Dataset

if TYPE_CHECKING:
    from sentry.anomaly_detection.inputs.measurements import SeriesQuery


def _snuba_query(series: SeriesQuery, environment: str, dimension: str = "") -> dict[str, Any]:
    errors = series["dataset"] == "errors"
    filters = (
        series["query"],
        dimension,
        '(!has:environment OR environment:"")' if environment == "" else "",
    )
    return {
        "dataset": Dataset.Events.value if errors else Dataset.EventsAnalyticsPlatform.value,
        "eventTypes": [] if errors else ["trace_item_span"],
        "aggregate": series["aggregate"],
        "query": " AND ".join(filter(None, filters)),
        "environment": environment,
        "timeWindow": 60,
    }


def anomaly_highlight(source: dict[str, Any], project_ids: list[int]) -> dict[str, Any] | None:
    """The root series ADv2 saw move, scoped to its project, environment and dimension."""
    projects = source.get("project_ids") or []
    evidence = source.get("evidence") or {}
    series: SeriesQuery | None = evidence.get("series")
    if not series or series.get("dataset") not in ("errors", "spans"):
        return None
    if len(projects) != 1 or projects[0] not in project_ids:
        return None

    environment = source["environment"]
    title = f"{evidence['signal']} · {evidence['metric']} · {evidence['change_type']}"
    dimension = ""
    if field := series.get("group_by"):
        if value := evidence.get("dimension_value"):
            title += f" · {value}"
            try:
                dimension = build_escaped_term_filter(field, [value])
            except InvalidSearchQuery:
                return None
        else:
            dimension = f'(!has:{field} OR {field}:"")'

    highlight: dict[str, Any] = {
        "projectId": str(projects[0]),
        "start": (datetime.fromisoformat(evidence["started_at"]) - timedelta(hours=1)).isoformat(),
        "end": (datetime.fromisoformat(source["detected_at"]) + timedelta(minutes=1)).isoformat(),
    }
    if per := series.get("per"):
        if series["dataset"] == per["dataset"] == "spans":
            series = {
                **per,
                "aggregate": f"equation|count_if(`{series['query']}`) / {per['aggregate']}",
            }
        elif series["dataset"] == "errors" and per["dataset"] == "spans":
            # Explore cannot divide across datasets. Chart errors and link to the request count.
            title = "Error count · detector fired on errors per request"
            highlight["requestsQuery"] = _snuba_query(per, environment)
        else:
            return None
    elif evidence["signal"] == "new_issue":
        title = "Users affected by the lead issue"
    return {**highlight, "title": title, "snubaQuery": _snuba_query(series, environment, dimension)}
