"""Build minute readings by offset from the start of a ten-minute incident."""

from datetime import timedelta

from sentry.anomaly_detection.contracts import Minute, utc_minute
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.seer.anomaly_context.snuba_measurements import MinuteReading, MinuteReadings

START = utc_minute(2025, 1, 2, 12)
WINDOWS = IncidentWindows.from_start(START, now=START + timedelta(minutes=10))


def readings(values: dict[int, float]) -> MinuteReadings:
    return {minute(offset): MinuteReading(value, value) for offset, value in values.items()}


def minute(offset: int) -> Minute:
    return Minute(START + timedelta(minutes=offset))
