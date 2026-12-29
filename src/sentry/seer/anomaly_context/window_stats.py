"""Summarize one window of per-minute readings."""

from __future__ import annotations

import statistics
from datetime import timedelta
from operator import itemgetter

from sentry.anomaly_detection.contracts import as_minute
from sentry.seer.anomaly_context.incident_windows import ONE_MINUTE, Period, iso
from sentry.seer.anomaly_context.seer_payload import Burst, EarlierBursts
from sentry.seer.anomaly_context.snuba_measurements import MinuteReadings

_BURST_SHARE = 0.8
_BURST_GAP = timedelta(minutes=5)
_LATEST_BURSTS = 5


class WindowStats:
    """One window of a series. `known` leaves out minutes without a value."""

    def __init__(self, points: MinuteReadings, period: Period) -> None:
        self.start = period.start
        self.points = {at: point for at, point in points.items() if at in period}
        self.known = {
            at: point.value for at, point in self.points.items() if point.value is not None
        }
        self.mean = statistics.fmean(self.known.values()) if self.known else None
        self.peak = max(self.known.values(), default=None)

    @property
    def total(self) -> float | None:
        return sum(self.known.values()) if self.known else None

    @property
    def p95(self) -> float | None:
        values = sorted(self.known.values())
        return values[round(0.95 * (len(values) - 1))] if values else None

    @property
    def samples(self) -> float | None:
        if not self.known:
            return None
        total = 0.0
        for at in self.known:
            samples = self.points[at].samples
            if samples is None:
                return None
            total += samples
        return total

    def timeline(self) -> list[float | None]:
        if not self.points:
            return []
        first = as_minute(self.start)
        count = (max(self.points) - first) // ONE_MINUTE + 1
        return [self.known.get(first + i * ONE_MINUTE) for i in range(count)]

    def bursts(self, incident_peak: float | None) -> EarlierBursts | None:
        if not self.known or incident_peak is None:
            return None
        typical = statistics.median(self.known.values())
        high = incident_peak * _BURST_SHARE
        if typical >= high:
            return None
        bursts: list[Burst] = []
        previous = None
        for at, value in sorted(self.known.items()):
            if value < high:
                continue
            burst = Burst(at=iso(at), peak=value, samples=self.points[at].samples)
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
            minutes_with_data=len(self.known),
        )
