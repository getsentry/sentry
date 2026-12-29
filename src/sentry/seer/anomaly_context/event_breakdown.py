"""Compare each field's top values during the incident with the 24 hours before it."""

from __future__ import annotations

from sentry.anomaly_detection.inputs.measurements import SeriesQuery
from sentry.seer.anomaly_context.incident_windows import IncidentWindows, Period
from sentry.seer.anomaly_context.measurement_plan import FAILURE_COUNT
from sentry.seer.anomaly_context.seer_payload import Breakdown, BreakdownRow, FailedBreakdown
from sentry.seer.anomaly_context.snuba_measurements import (
    FieldValue,
    MinuteReadings,
    SnubaMeasurements,
)
from sentry.seer.anomaly_context.window_stats import WindowStats

_TOP_VALUES = 5
_ROWS_IN_SUMMARY = 3


def read_event_breakdown(
    measurements: SnubaMeasurements, field: str, query: SeriesQuery
) -> Breakdown | FailedBreakdown:
    windows = measurements.scope.windows
    try:
        totals = measurements.minute_readings(query)
        values = measurements.top_values(field, query, windows.incident, _TOP_VALUES)
        return compare_values(
            field,
            query["aggregate"],
            values=measurements.value_minutes(field, query, values),
            totals=totals,
            windows=windows,
        )
    except Exception as error:
        return FailedBreakdown(
            field=field, ok=False, error=measurements.scope.report_failure("breakdown", error)
        )


def compare_values(
    field: str,
    aggregate: str,
    *,
    values: dict[FieldValue, MinuteReadings],
    totals: MinuteReadings,
    windows: IncidentWindows,
) -> Breakdown:
    """Compare each value's share of all events, and its peak with its earlier ones."""
    incident_total = _complete(totals, windows.incident)
    baseline_total = _complete(totals, windows.hour_before)
    history_total = _complete(totals, windows.preceding_day)
    rows = []
    for value, readings in values.items():
        incident = _complete(readings, windows.incident)
        baseline = _complete(readings, windows.hour_before)
        history = _complete(readings, windows.preceding_day)
        rows.append(
            BreakdownRow(
                value=value,
                incident=_count(incident),
                incidentShare=_share(incident, incident_total),
                incidentMean=incident.mean,
                incidentPeak=incident.peak,
                baseline=_count(baseline),
                baselineShare=_share(baseline, baseline_total),
                preceding24hShare=_share(history, history_total),
                preceding24hMean=history.mean,
                preceding24hPeak=history.peak,
                earlierBursts=history.bursts(incident.peak),
            )
        )
    shown = "; ".join(_describe(row) for row in rows[:_ROWS_IN_SUMMARY])
    counted = " by failed spans" if aggregate == FAILURE_COUNT else ""
    return Breakdown(
        field=field,
        ok=True,
        summary=f"Top {field}{counted}: {shown or f'No events by {field} in the incident window'}",
        error=None,
        rows=rows,
    )


def _complete(readings: MinuteReadings, period: Period) -> WindowStats:
    complete = {at: reading for at, reading in readings.items() if not reading.incomplete}
    return WindowStats(complete, period)


def _count(stats: WindowStats) -> int | None:
    return None if stats.total is None else round(stats.total)


def _share(stats: WindowStats, total: WindowStats) -> float | None:
    if stats.total is None or not total.total:
        return None
    # The total is a separate, earlier read that can miss late events.
    return min(1.0, stats.total / total.total)


def _describe(row: BreakdownRow) -> str:
    text = (
        f"{row['value']}: {row['incident']} ({_percent(row['incidentShare'])}) "
        f"vs {row['baseline']} ({_percent(row['baselineShare'])}) in the previous hour "
        f"and {_percent(row['preceding24hShare'])} of the preceding 24h"
    )
    if bursts := row["earlierBursts"]:
        text += f", with {bursts['count']} earlier bursts near its incident peak"
    return text


def _percent(share: float | None) -> str:
    return "unknown share" if share is None else f"{share:.0%}"
