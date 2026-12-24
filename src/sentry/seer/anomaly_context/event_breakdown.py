"""Compare how events are distributed during the incident and the previous hour.

For each field, rank values by incident count and compare their shares of all
matching events in each window. For example, a release might account for 70% of
errors during the incident and 10% in the previous hour.
"""

from __future__ import annotations

from sentry.anomaly_detection.inputs.measurements import SeriesQuery
from sentry.seer.anomaly_context.incident_windows import IncidentWindows, Period
from sentry.seer.anomaly_context.investigation_scope import read_error
from sentry.seer.anomaly_context.measurement_plan import FAILURE_COUNT
from sentry.seer.anomaly_context.seer_payload import Breakdown, BreakdownRow, FailedBreakdown
from sentry.seer.anomaly_context.snuba_measurements import (
    MinuteReadings,
    SnubaMeasurements,
    ValueCount,
)

INCIDENT_ROWS = 5
# Deeper, so a value ranked lower before the incident still gets its count.
BASELINE_ROWS = 100
_ROWS_IN_SUMMARY = 3


def read_event_breakdown(
    measurements: SnubaMeasurements, field: str, query: SeriesQuery
) -> Breakdown | FailedBreakdown:
    windows = measurements.scope.windows
    try:
        return compare_event_shares(
            field,
            query["aggregate"],
            readings=measurements.minute_readings(query),
            incident=measurements.top_values(field, query, windows.incident, INCIDENT_ROWS),
            baseline=measurements.top_values(field, query, windows.hour_before, BASELINE_ROWS),
            windows=windows,
        )
    except Exception as error:
        return FailedBreakdown(field=field, ok=False, error=read_error("breakdown", error))


def compare_event_shares(
    field: str,
    aggregate: str,
    *,
    incident: list[ValueCount],
    baseline: list[ValueCount],
    readings: MinuteReadings,
    windows: IncidentWindows,
) -> Breakdown:
    """Use the full time series for each total, including values outside the top rows."""
    incident_total = _total(readings, windows.incident)
    baseline_total = _total(readings, windows.hour_before)
    counts_before = dict(baseline)
    # A value missing from a full page may only have ranked lower.
    missing = None if len(baseline) == BASELINE_ROWS else 0
    rows = []
    for value, count in incident:
        before = counts_before.get(value, missing)
        rows.append(
            BreakdownRow(
                value=value,
                incident=count,
                incidentShare=_share(count, incident_total),
                baseline=before,
                baselineShare=_share(before, baseline_total) if before is not None else None,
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


def _total(readings: MinuteReadings, period: Period) -> float:
    # The rows count events in incomplete minutes too.
    return sum(p.value for at, p in readings.items() if at in period and p.value is not None)


def _share(count: int, total: float) -> float:
    # The top values and the total are separate reads. Late arrivals can make them disagree.
    if count > total:
        raise ValueError("Breakdown exceeds the measured total")
    return count / total if total else 0.0


def _describe(row: BreakdownRow) -> str:
    share = row["baselineShare"]
    before = (
        f"{row['baseline']} ({share:.0%})"
        if share is not None
        else f"unknown (outside the top {BASELINE_ROWS})"
    )
    return f"{row['value']}: {row['incident']} ({row['incidentShare']:.0%}) vs baseline {before}"
