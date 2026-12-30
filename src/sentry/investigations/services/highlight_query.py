import logging
from typing import Any

import msgspec

from sentry.anomaly_detection.contracts import Signal
from sentry.anomaly_detection.inputs.measurements import FiringSeries, SeriesQuery
from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.snuba.dataset import Dataset

logger = logging.getLogger(__name__)


def _snuba_query(
    series: SeriesQuery, environment: str, dimension: str | None = None
) -> dict[str, Any]:
    filters = [series["query"]]
    if field := series.get("group_by"):
        if dimension is None:
            raise ValueError("Grouped firing series needs a dimension")
        if field == "issue.id":
            # Numeric search fields reject quoted values.
            filters.append(f"issue.id:{int(dimension)}")
        elif dimension:
            filters.append(build_escaped_term_filter(field, [dimension]))
        else:
            filters.append(f'(!has:{field} OR {field}:"")')
    if environment == "":
        filters.append('(!has:environment OR environment:"")')
    dataset, event_types = {
        "errors": (Dataset.Events.value, []),
        "spans": (Dataset.EventsAnalyticsPlatform.value, ["trace_item_span"]),
    }[series["dataset"]]
    return {
        "dataset": dataset,
        "eventTypes": event_types,
        "aggregate": series["aggregate"],
        "query": " AND ".join(filter(None, filters)),
        "environment": environment,
        "timeWindow": 60,
    }


def anomaly_highlight(source: dict[str, Any], project_ids: list[int]) -> dict[str, Any] | None:
    """Project Seer's normalized firing series and investigation window into a monitor query."""
    if "firing_series" not in source:
        return None  # Older checkpoints predate firing_series.
    try:
        (project,) = source["project_ids"]
        if project not in project_ids:
            return None
        series = msgspec.convert(source["firing_series"], type=FiringSeries)
        query = _snuba_query(series, source["environment"], series.get("dimension_value"))
        window = source["query_windows"]
        evidence = source["evidence"]
        title = f"{evidence['signal']} · {evidence['metric']} · {evidence['change_type']}"
        if value := series.get("dimension_value"):
            title += f" · {value}"
        highlight: dict[str, Any] = {
            "projectId": str(project),
            "start": window["baseline"]["start"],
            "end": window["incident"]["end"],
            "snubaQuery": query,
            "title": title,
        }
        if incident_start := window["incident"].get("start"):
            highlight["incidentStart"] = incident_start
        if per := series.get("per"):
            denominator = _snuba_query(per, source["environment"])
            if series["dataset"] == "errors" and per["dataset"] == "spans":
                highlight["title"] = "Error count · detector fired on errors per request"
                highlight["requestsQuery"] = denominator
            elif (
                series["dataset"] == per["dataset"] == "spans" and series["aggregate"] == "count()"
            ):
                highlight["snubaQuery"] = {
                    **denominator,
                    "aggregate": f"equation|count_if(`{series['query']}`) / {per['aggregate']}",
                }
            else:
                raise ValueError("Unsupported rate series")
        elif evidence["signal"] == Signal.NEW_ISSUE:
            highlight["title"] = (
                "Users affected by this issue"
                if "group_by" in series
                else "Users affected by this failure"
            )
        return highlight
    except (KeyError, TypeError, ValueError, InvalidSearchQuery, msgspec.ValidationError) as exc:
        logger.warning(
            "investigations.highlight_query.invalid", extra={"error_type": type(exc).__name__}
        )
        return None
