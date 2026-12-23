"""A field's top values in the incident, as shares of its events, against the hour before."""

from __future__ import annotations

from typing import NamedTuple

from sentry.seer.anomaly_context.queries import FAILURE_COUNT
from sentry.seer.anomaly_context.types import Breakdown, BreakdownRow
from sentry.seer.anomaly_context.windows import AnomalyWindows, MinuteReadings, Period

INCIDENT_ROWS = 5
# Deeper, so a value ranked lower before the incident still gets its count.
BASELINE_ROWS = 100
_ROWS_IN_SUMMARY = 3


class ValueCount(NamedTuple):
    value: str | int | float | None
    events: int


def break_down(
    field: str,
    aggregate: str,
    *,
    incident: list[ValueCount],
    baseline: list[ValueCount],
    readings: MinuteReadings,
    windows: AnomalyWindows,
) -> Breakdown:
    """`readings` count every event the rows are a share of."""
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
                incidentShare=count / incident_total,
                baseline=before,
                baselineShare=before / baseline_total if before is not None else None,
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


def failed_breakdown(field: str, error: str) -> Breakdown:
    return Breakdown(field=field, ok=False, summary="", error=error, rows=[])


def _total(readings: MinuteReadings, period: Period) -> float:
    # The rows count events in incomplete minutes too.
    return sum(readings.known(period)) or 1


def _describe(row: BreakdownRow) -> str:
    share = row["baselineShare"]
    before = (
        f"{row['baseline']} ({share:.0%})"
        if share is not None
        else f"unknown (outside the top {BASELINE_ROWS})"
    )
    return f"{row['value']}: {row['incident']} ({row['incidentShare']:.0%}) vs baseline {before}"
