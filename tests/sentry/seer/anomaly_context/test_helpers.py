"""Build minute readings around a fixed incident for series and breakdown tests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import timedelta

from sentry.anomaly_detection.contracts import Minute, utc_minute
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.seer.anomaly_context.snuba_measurements import MinuteReading, MinuteReadings

START = utc_minute(2025, 1, 2, 12)
WINDOWS = IncidentWindows.from_start(START, now=START + timedelta(minutes=10))


def minute(offset: int) -> Minute:
    return Minute(START + timedelta(minutes=offset))


def readings(
    incident: Sequence[float | None],
    *,
    hour_before: float | None = 0,
    earlier: Mapping[int, float] | None = None,
    sampled: float | None = 1,
) -> MinuteReadings:
    """`earlier` is by minute offset, and `sampled` is the share of the events that were stored."""
    values = {
        **{minute(offset): hour_before for offset in range(-60, 0)},
        **{minute(offset): value for offset, value in (earlier or {}).items()},
        **{minute(offset): value for offset, value in enumerate(incident)},
    }
    return {
        at: MinuteReading(value, None if sampled is None or value is None else value * sampled)
        for at, value in values.items()
    }
