"""Compare a series during the incident with the previous hour and the 24 hours before it."""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import timedelta
from operator import itemgetter
from typing import Annotated, Literal, NotRequired, TypedDict

from sentry.anomaly_detection.contracts import Metric, Minute, as_minute
from sentry.anomaly_detection.inputs.measurements import AGGREGATES, FiringSeries
from sentry.apidocs.descriptions import ApiDescription
from sentry.seer.anomaly_context.incident_windows import ONE_MINUTE, IncidentWindows, Period
from sentry.seer.anomaly_context.investigation_scope import ReadFailure
from sentry.seer.anomaly_context.snuba_measurements import (
    MinuteReading,
    MinuteReadings,
    SnubaMeasurements,
)

# A minute belongs to a burst at 80% of the incident's peak. Seer's prompts quote this share.
_BURST_SHARE = 0.8
# High minutes this close together are one burst.
_BURST_GAP = timedelta(minutes=5)
_LATEST_BURSTS = 5
_UNIQUE_USERS = AGGREGATES[Metric.COUNT_UNIQUE_USER]


class Burst(TypedDict):
    at: Minute
    peak: float
    samples: float | None


class EarlierBursts(TypedDict):
    count: int
    largest: Burst | None
    latest: Annotated[list[Burst], ApiDescription("Oldest first")]
    typical_minute: Annotated[
        float, ApiDescription("The median minute in the 24 hours before the incident")
    ]
    minutes_with_data: Annotated[int, ApiDescription("Out of the 1,440 before the incident")]


class SeriesComparison(TypedDict):
    series: FiringSeries
    ok: Literal[True]
    error: None
    incident_values: Annotated[list[float | None], ApiDescription("One value per complete minute")]
    incident_unique_users: NotRequired[
        Annotated[
            int,
            ApiDescription(
                "For count_unique(user) on errors, counts each user once over the whole incident"
            ),
        ]
    ]
    incident_mean: float | None
    incident_peak: float | None
    incident_samples: Annotated[
        float | None, ApiDescription("Stored spans behind the values. Null for error counts")
    ]
    last_15m_mean: float | None
    last_15m_samples: Annotated[float | None, ApiDescription("Stored events behind the mean")]
    baseline_mean: Annotated[
        float | None, ApiDescription("The baseline is the hour before the incident")
    ]
    baseline_p95: float | None
    baseline_max: float | None
    preceding_24h_mean: float | None
    preceding_24h_peak: float | None
    earlier_bursts: Annotated[
        EarlierBursts | None,
        ApiDescription("Times in the 24 hours before the incident that came close to its peak"),
    ]
    ratio_to_baseline_mean: float | None


class FailedComparison(ReadFailure):
    series: FiringSeries


def compare_series(
    measurements: SnubaMeasurements, series: FiringSeries
) -> SeriesComparison | FailedComparison:
    try:
        numerator = measurements.minute_readings(series)
        per = series.get("per")
        denominator = measurements.minute_readings(per) if per else None
        result = MeasuredSeries(series, numerator, denominator).compare(measurements.scope.windows)
    except Exception as error:
        return FailedComparison(
            series=series, ok=False, error=measurements.scope.report_failure("series", error)
        )

    minutes = len(result["incident_values"])
    if (
        minutes
        and per is None
        and series["dataset"] == "errors"
        and series["aggregate"] == _UNIQUE_USERS
    ):
        start = measurements.scope.windows.incident.start
        try:
            result["incident_unique_users"] = measurements.error_count(
                series, Period(start, start + minutes * ONE_MINUTE)
            )
        except Exception as error:
            measurements.scope.report_failure("unique_users", error)
    return result


@dataclass(frozen=True)
class MeasuredSeries:
    series: FiringSeries
    readings: MinuteReadings
    per: MinuteReadings | None = None

    def compare(self, windows: IncidentWindows) -> SeriesComparison:
        readings = self.readings if self.per is None else _divide(self.readings, self.per)
        incident = WindowStats(readings, windows.incident)
        recent = WindowStats(readings, windows.recent)
        baseline = WindowStats(readings, windows.hour_before)
        history = WindowStats(readings, windows.preceding_day)
        ratio = (
            incident.mean / baseline.mean if baseline.mean and incident.mean is not None else None
        )
        return SeriesComparison(
            series=self.series,
            ok=True,
            error=None,
            incident_values=incident.timeline(),
            incident_mean=incident.mean,
            incident_peak=incident.peak,
            incident_samples=incident.samples,
            last_15m_mean=recent.mean,
            last_15m_samples=recent.samples,
            baseline_mean=baseline.mean,
            baseline_p95=baseline.p95,
            baseline_max=baseline.peak,
            preceding_24h_mean=history.mean,
            preceding_24h_peak=history.peak,
            earlier_bursts=history.bursts(incident.peak),
            ratio_to_baseline_mean=ratio,
        )


def _divide(readings: MinuteReadings, per: MinuteReadings) -> MinuteReadings:
    """Turn counts into a rate for each minute.

    6 errors in a minute with 300 requests is 0.02. A minute without requests has no rate.
    """
    rates = {}
    for at, reading in readings.items():
        requests = per.get(at)
        if requests is None or not requests.value or reading.value is None:
            rates[at] = MinuteReading(None, None)
        else:
            rates[at] = MinuteReading(reading.value / requests.value, requests.samples)
    return rates


class WindowStats:
    """One window of a series.

    `values` leaves out minutes that have no value, like a p95 without requests.
    """

    def __init__(self, readings: MinuteReadings, period: Period) -> None:
        self.start = period.start
        self.readings = {at: reading for at, reading in readings.items() if at in period}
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
