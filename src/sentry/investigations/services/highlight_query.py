from typing import Any

from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.snuba.dataset import Dataset


def _snuba_query(series: dict[str, Any], environment: str) -> dict[str, Any]:
    filters = [series["query"]]
    if field := series.get("group_by"):
        value = series["dimension_value"]
        if field == "issue.id":
            # Numeric search fields reject quoted values.
            filters.append(f"issue.id:{int(value)}")
        elif value:
            filters.append(build_escaped_term_filter(field, [value]))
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
    try:
        (project,) = source["project_ids"]
        if project not in project_ids:
            return None
        series = source["firing_series"]
        query = _snuba_query(series, source["environment"])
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
                return None
        elif evidence["signal"] == "new_issue":
            highlight["title"] = "Users affected by the lead issue"
        return highlight
    except (KeyError, TypeError, ValueError, InvalidSearchQuery):
        # Older or unrepresentable evidence can still start an investigation.
        return None
