"""Summarize one window of per-minute readings."""

from __future__ import annotations

import statistics
from datetime import timedelta
from operator import itemgetter
from typing import TypedDict

from sentry.anomaly_detection.contracts import Minute, as_minute
from sentry.seer.anomaly_context.incident_windows import ONE_MINUTE, Period
from sentry.seer.anomaly_context.snuba_measurements import MinuteReadings

# A minute belongs to a burst at 80% of the incident's peak. Seer's prompts quote this share.
_BURST_SHARE = 0.8
# High minutes this close together are one burst.
_BURST_GAP = timedelta(minutes=5)
_LATEST_BURSTS = 5


class Burst(TypedDict):
    at: Minute
    peak: float
    samples: float | None


class EarlierBursts(TypedDict):
    count: int
    largest: Burst | None
    latest: list[Burst]  # Oldest first.
    typical_minute: float
    minutes_with_data: int


class WindowStats:
    """One window of a series, without the minutes that are still being ingested.

    `values` also leaves out finished minutes that have no value, like a p95 without requests.
    """

    def __init__(self, readings: MinuteReadings, period: Period) -> None:
        self.start = period.start
        self.readings = {
            at: reading
            for at, reading in readings.items()
            if at in period and not reading.incomplete
        }
        self.values = {
            at: reading.value for at, reading in self.readings.items() if reading.value is not None
        }
        self.mean = statistics.fmean(self.values.values()) if self.values else None
        self.peak = max(self.values.values(), default=None)

    @property
    def total(self) -> float | None:
        return sum(self.values.values()) if self.values else None

    @property
    def p95(self) -> float | None:
        values = sorted(self.values.values())
        return values[round(0.95 * (len(values) - 1))] if values else None

    @property
    def samples(self) -> float | None:
        """How many stored events the values come from, if every minute reported it."""
        if not self.values:
            return None
        total = 0.0
        for at in self.values:
            samples = self.readings[at].samples
            if samples is None:
                return None
            total += samples
        return total

    def timeline(self) -> list[float | None]:
        if not self.readings:
            return []
        first = as_minute(self.start)
        count = (max(self.readings) - first) // ONE_MINUTE + 1
        return [self.values.get(first + i * ONE_MINUTE) for i in range(count)]

    def bursts(self, incident_peak: float | None) -> EarlierBursts | None:
        """Find earlier bursts that came close to the incident's peak."""
        if not self.values or incident_peak is None:
            return None
        typical = statistics.median(self.values.values())
        high = incident_peak * _BURST_SHARE
        if typical >= high:
            return None
        bursts: list[Burst] = []
        previous = None
        for at, value in sorted(self.values.items()):
            if value < high:
                continue
            burst = Burst(at=at, peak=value, samples=self.readings[at].samples)
            if previous is None or at - previous > _BURST_GAP:
                bursts.append(burst)
            elif value > bursts[-1]["peak"]:
                bursts[-1] = burst
            previous = at
        return EarlierBursts(
            count=len(bursts),
            largest=max(bursts, key=itemgetter("peak"), default=None),
            latest=bursts[-_LATEST_BURSTS:],
            typical_minute=typical,
            minutes_with_data=len(self.values),
        )
