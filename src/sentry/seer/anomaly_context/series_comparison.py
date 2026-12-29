"""Compare a series during the incident with the previous hour and the 24 hours before it."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal, TypedDict

from sentry.anomaly_detection.contracts import Metric
from sentry.anomaly_detection.inputs.measurements import AGGREGATES, FiringSeries
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.seer.anomaly_context.investigation_scope import ReadFailure
from sentry.seer.anomaly_context.snuba_measurements import (
    MinuteReading,
    MinuteReadings,
    SnubaMeasurements,
)
from sentry.seer.anomaly_context.window_stats import EarlierBursts, WindowStats

# Fewer events or samples than this can't show a change either way.
_MIN_EVENTS = 10
_MIN_SAMPLES = 100
# How many standard deviations away from the expected count is a real change.
_SIGMAS = 3
_METRICS = {aggregate: metric for metric, aggregate in AGGREGATES.items()}


class Significance(TypedDict):
    passed: bool | None  # None when the readings can't tell.
    events: float | None
    total: float | None  # A rate's denominator.
    expected: float | None
    samples: float | None
    reason: str


class SeriesComparison(TypedDict):
    series: FiringSeries
    ok: Literal[True]
    error: None
    incident_values: list[float | None]
    incident_mean: float | None
    incident_peak: float | None
    last_15m_mean: float | None
    last_15m_samples: float | None  # Stored events behind the mean.
    baseline_mean: float | None
    baseline_p95: float | None
    baseline_max: float | None
    preceding_24h_mean: float | None
    preceding_24h_peak: float | None
    earlier_bursts: EarlierBursts | None
    ratio_to_baseline_mean: float | None
    significance: Significance


class FailedComparison(ReadFailure):
    series: FiringSeries


def compare_series(
    measurements: SnubaMeasurements, series: FiringSeries
) -> SeriesComparison | FailedComparison:
    try:
        numerator = measurements.minute_readings(series)
        per = series.get("per")
        denominator = measurements.minute_readings(per) if per else None
        return MeasuredSeries(series, numerator, denominator).compare(measurements.scope.windows)
    except Exception as error:
        return FailedComparison(
            series=series, ok=False, error=measurements.scope.report_failure("series", error)
        )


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
            last_15m_mean=recent.mean,
            last_15m_samples=recent.samples,
            baseline_mean=baseline.mean,
            baseline_p95=baseline.p95,
            baseline_max=baseline.peak,
            preceding_24h_mean=history.mean,
            preceding_24h_peak=history.peak,
            earlier_bursts=history.bursts(incident.peak),
            ratio_to_baseline_mean=ratio,
            significance=self._significance(incident, baseline),
        )

    def _significance(self, incident: WindowStats, baseline: WindowStats) -> Significance:
        """Choose how to check whether the change could be random variation."""
        if not incident.values:
            return _unknown("no complete incident buckets with usable data")
        metric = _METRICS[self.series["aggregate"]]
        if metric == Metric.FAILURE_RATE:
            return _unknown("failure_rate() does not report observed failure counts")
        if metric.is_count:
            return self._count_significance(incident, baseline)
        if self.per is not None:
            return _unknown("the rate numerator is not a count")
        return _latency_significance(incident)

    def _count_significance(self, incident: WindowStats, baseline: WindowStats) -> Significance:
        """Compare the incident's events with the number the previous hour predicts.

        60 errors in the previous hour predict 10 for a ten-minute incident. A rate goes by
        traffic instead: 60 errors in 600 requests predict 10 for an incident with 100 requests.
        """
        if not baseline.values:
            return _unknown("no complete previous-hour buckets to compare with")
        events = _events(self.readings, incident)
        events_before = _events(self.readings, baseline)
        total = None
        if self.per is None:
            expected = events_before * len(incident.values) / len(baseline.values)
        elif not _METRICS[self.series["per"]["aggregate"]].is_count:
            return _unknown("the rate denominator is not a count")
        else:
            total = _events(self.per, incident)
            expected = events_before * total / _events(self.per, baseline)

        samples = None
        stored_share = 1.0
        if self._is_extrapolated:
            samples = _samples(self.readings, incident)
            samples_before = _samples(self.readings, baseline)
            if samples is None or samples_before is None:
                return _unknown(
                    "the span count may be extrapolated and its sample count was not reported"
                )
            # Use the lower share for both, so a sampling change can't look like a spike.
            stored_share = min(
                1.0,
                samples / events if events else 1.0,
                samples_before / events_before if events_before else 1.0,
            )

        outcome, passed = _judge_change(events * stored_share, expected * stored_share)
        of_total = "" if total is None else f" out of {total:g}"
        stored = "" if samples is None else f" (estimated from {samples:g} stored spans)"
        return Significance(
            passed=passed,
            events=events,
            total=total,
            expected=expected,
            samples=samples,
            reason=f"{events:g} events{of_total}{stored}, {expected:.1f} expected from the "
            f"previous hour: {outcome}",
        )

    @property
    def _is_extrapolated(self) -> bool:
        """Whether Sentry stores a sample of the events and estimates the full count."""
        return (
            self.series["dataset"] == "spans"
            and _METRICS[self.series["aggregate"]] != Metric.COUNT_SAMPLE
        )


def _divide(readings: MinuteReadings, per: MinuteReadings) -> MinuteReadings:
    """Turn counts into a rate for each minute.

    6 errors in a minute with 300 requests is 0.02. A minute without requests has no rate.
    """
    rates = {}
    for at, reading in readings.items():
        requests = per.get(at)
        if requests is None or requests.incomplete or not requests.value or reading.value is None:
            rates[at] = MinuteReading(None, None, reading.incomplete)
        else:
            rates[at] = MinuteReading(
                reading.value / requests.value, requests.samples, reading.incomplete
            )
    return rates


def _events(readings: MinuteReadings, window: WindowStats) -> float:
    """Count events only in the minutes the window has a value for."""
    return sum(readings[at].value or 0 for at in window.values)


def _samples(readings: MinuteReadings, window: WindowStats) -> float | None:
    total = 0.0
    for at in window.values:
        value, samples, _ = readings[at]
        if value and samples is None:
            return None
        total += samples or 0
    return total


def _judge_change(events: float, expected: float) -> tuple[str, bool]:
    """Counts vary by about the square root of what's expected, even when nothing changed.

    With 25 expected, that's 5. A real change is more than three times that away: over 40 or
    under 10.
    """
    if max(events, expected) < _MIN_EVENTS:
        return f"fewer than {_MIN_EVENTS} stored events, too few to tell", False
    if abs(events - expected) <= _SIGMAS * math.sqrt(expected):
        return "within normal variation", False
    return ("a real increase" if events > expected else "a real drop"), True


def _latency_significance(incident: WindowStats) -> Significance:
    """Only check that there are enough samples to trust the percentile."""
    if incident.samples is None:
        return _unknown("the sample count was not reported")
    passed = incident.samples >= _MIN_SAMPLES
    too_few = "" if passed else f", under {_MIN_SAMPLES}: too few to tell"
    return Significance(
        passed=passed,
        events=None,
        total=None,
        expected=None,
        samples=incident.samples,
        reason=f"{incident.samples:g} samples in the incident{too_few}",
    )


def _unknown(reason: str) -> Significance:
    return Significance(
        passed=None, events=None, total=None, expected=None, samples=None, reason=reason
    )
