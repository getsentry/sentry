"""Compare each field's top values during the incident with the 24 hours before it."""

from __future__ import annotations

from typing import Annotated, Literal, TypedDict

from sentry.anomaly_detection.inputs.measurements import SeriesQuery
from sentry.apidocs.descriptions import ApiDescription
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.seer.anomaly_context.investigation_scope import ReadFailure
from sentry.seer.anomaly_context.series_comparison import EarlierBursts, WindowStats
from sentry.seer.anomaly_context.snuba_measurements import (
    FieldValue,
    MinuteReadings,
    SnubaMeasurements,
)

_TOP_VALUES = 5


class BreakdownRow(TypedDict):
    value: FieldValue
    incident: Annotated[
        int | None, ApiDescription("Events during the incident. Null without complete minutes")
    ]
    incident_samples: Annotated[
        float | None, ApiDescription("Stored events behind the count. Null for errors")
    ]
    incident_share: Annotated[
        float | None, ApiDescription("This value's share of all events during the incident")
    ]
    incident_mean: Annotated[float | None, ApiDescription("Events per minute")]
    incident_peak: Annotated[float | None, ApiDescription("Events in the highest minute")]
    baseline: Annotated[int | None, ApiDescription("Events in the hour before the incident")]
    baseline_share: float | None
    preceding_24h_share: float | None
    preceding_24h_mean: float | None
    preceding_24h_peak: float | None
    earlier_bursts: EarlierBursts | None


class Breakdown(TypedDict):
    field: str
    aggregate: Annotated[str, ApiDescription("What the rows count: all events, or only failures")]
    ok: Literal[True]
    error: None
    rows: list[BreakdownRow]


class FailedBreakdown(ReadFailure):
    field: str


def read_event_breakdown(
    measurements: SnubaMeasurements, field: str, query: SeriesQuery
) -> Breakdown | FailedBreakdown:
    try:
        totals = measurements.minute_readings(query)
        values = measurements.top_value_minutes(field, query, _TOP_VALUES)
        return Breakdown(
            field=field,
            aggregate=query["aggregate"],
            ok=True,
            error=None,
            rows=compare_values(values, totals, measurements.scope.windows),
        )
    except Exception as error:
        return FailedBreakdown(
            field=field, ok=False, error=measurements.scope.report_failure("breakdown", error)
        )


def compare_values(
    values: dict[FieldValue, MinuteReadings], totals: MinuteReadings, windows: IncidentWindows
) -> list[BreakdownRow]:
    """Compare each value's share of all events, and its peak with its earlier ones."""
    incident_total = WindowStats(totals, windows.incident)
    baseline_total = WindowStats(totals, windows.hour_before)
    history_total = WindowStats(totals, windows.preceding_day)
    rows = []
    for value, readings in values.items():
        incident = WindowStats(readings, windows.incident)
        baseline = WindowStats(readings, windows.hour_before)
        history = WindowStats(readings, windows.preceding_day)
        rows.append(
            BreakdownRow(
                value=value,
                incident=_count(incident),
                incident_samples=incident.samples,
                incident_share=_share(incident, incident_total),
                incident_mean=incident.mean,
                incident_peak=incident.peak,
                baseline=_count(baseline),
                baseline_share=_share(baseline, baseline_total),
                preceding_24h_share=_share(history, history_total),
                preceding_24h_mean=history.mean,
                preceding_24h_peak=history.peak,
                earlier_bursts=history.bursts(incident.peak),
            )
        )
    return rows


def _count(stats: WindowStats) -> int | None:
    return None if stats.total is None else round(stats.total)


def _share(stats: WindowStats, total: WindowStats) -> float | None:
    if stats.total is None or not total.total:
        return None
    # The total is a separate, earlier read that can miss late events.
    return min(1.0, stats.total / total.total)
