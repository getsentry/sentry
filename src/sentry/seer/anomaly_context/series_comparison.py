"""Compare each metric during the incident with its recent history.

Use the previous hour as the baseline and assess whether the readings support
the change. Search the full 24 hours before the incident for earlier bursts
comparable to the incident peak.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import timedelta
from operator import itemgetter

from sentry.anomaly_detection.contracts import Metric, as_minute
from sentry.anomaly_detection.inputs.measurements import AGGREGATES
from sentry.seer.anomaly_context.incident_windows import ONE_MINUTE, IncidentWindows, Period, iso
from sentry.seer.anomaly_context.investigation_scope import read_error
from sentry.seer.anomaly_context.seer_payload import (
    Burst,
    ContextSeries,
    EarlierBursts,
    FailedComparison,
    SeriesComparison,
    Significance,
)
from sentry.seer.anomaly_context.snuba_measurements import (
    MinuteReading,
    MinuteReadings,
    SnubaMeasurements,
)

_BURST_SHARE = 0.8
_BURST_GAP = timedelta(minutes=5)
_LATEST_BURSTS = 5
_MIN_EVENTS = 10
_MIN_SAMPLES = 100
_SIGMAS = 3
_METRICS = {aggregate: metric for metric, aggregate in AGGREGATES.items()}


def compare_series(
    measurements: SnubaMeasurements, series: ContextSeries
) -> SeriesComparison | FailedComparison:
    try:
        numerator = measurements.minute_readings(series)
        per = series.get("per")
        denominator = measurements.minute_readings(per) if per else None
        return MeasuredSeries(series, numerator, denominator).compare(measurements.scope.windows)
    except Exception as error:
        return FailedComparison(series=series, ok=False, error=read_error("series", error))


@dataclass(frozen=True)
class MeasuredSeries:
    series: ContextSeries
    readings: MinuteReadings
    per: MinuteReadings | None = None

    def compare(self, windows: IncidentWindows) -> SeriesComparison:
        points = self._complete_minutes()
        incident = _WindowStats(points, windows.incident)
        recent = _WindowStats(points, windows.recent)
        baseline = _WindowStats(points, windows.hour_before)
        history = _WindowStats(points, windows.preceding_day)
        significance = self._significance(incident, baseline)
        bursts = history.bursts(incident.peak)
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
            earlier_bursts=bursts,
            ratio_to_baseline_mean=ratio,
            significance=significance,
            summary=(
                f"Per-minute mean during the incident {_shown(incident.mean)}, peak {_shown(incident.peak)}. "
                f"Previous hour mean {_shown(baseline.mean)}, p95 {_shown(baseline.p95)}. "
                f"Preceding 24h mean {_shown(history.mean)}, peak {_shown(history.peak)} "
                f"across {len(history.known)} measured minutes."
            ),
        )

    def _complete_minutes(self) -> MinuteReadings:
        """Use the same usable minutes for the displayed rate and its expected event count."""
        points = {}
        for at, reading in self.readings.items():
            if reading.incomplete:
                continue
            if self.per is None:
                points[at] = reading
                continue
            per = self.per.get(at)
            if per is None or per.incomplete or not per.value or reading.value is None:
                points[at] = MinuteReading(None, None)
            else:
                points[at] = MinuteReading(reading.value / per.value, per.samples)
        return points

    def _significance(self, incident: _WindowStats, baseline: _WindowStats) -> Significance:
        """Match the evidence check in Seer's get_anomaly_context fallback.

        ADv2 scores the episode that triggered the investigation. Seer checks
        each series over the incident so far. Counts must move beyond the
        previous hour's expected range. For latency we only check sample size.
        """
        if not incident.known:
            return _unknown("no complete incident buckets with usable data")
        metric = _METRICS[self.series["aggregate"]]
        if metric == Metric.FAILURE_RATE:
            return _unknown("failure_rate() does not report observed failure counts")
        if not metric.is_count:
            if self.per is not None:
                return _unknown("the rate numerator is not a count")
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
        if not baseline.known:
            return _unknown("no complete previous-hour buckets to compare with")

        # Estimate counts over equal time, or over equal traffic for a per-request rate.
        events = sum(self.readings[at].value or 0 for at in incident.known)
        before = sum(self.readings[at].value or 0 for at in baseline.known)
        total = None
        if self.per is None:
            expected = before * len(incident.known) / len(baseline.known)
        else:
            if not _METRICS[self.series["per"]["aggregate"]].is_count:
                return _unknown("the rate denominator is not a count")
            total = sum(self.per[at].value or 0 for at in incident.known)
            expected = before * total / sum(self.per[at].value or 0 for at in baseline.known)

        samples = None
        stored_share = 1.0
        if self.series["dataset"] == "spans" and metric != Metric.COUNT_SAMPLE:
            # Compare at the lower sampling fraction so sampling changes cannot mimic a spike.
            if any(
                self.readings[at].value and self.readings[at].samples is None
                for at in (*incident.known, *baseline.known)
            ):
                return _unknown(
                    "the span count may be extrapolated and its sample count was not reported"
                )
            samples = sum(self.readings[at].samples or 0 for at in incident.known)
            samples_before = sum(self.readings[at].samples or 0 for at in baseline.known)
            stored_share = min(
                1.0, samples / events if events else 1.0, samples_before / before if before else 1.0
            )
        return _count_significance(events, expected, total, samples, stored_share)


class _WindowStats:
    """A slice of the series. Missing minutes are gaps, measured zeroes are observations."""

    def __init__(self, points: MinuteReadings, period: Period) -> None:
        self.start = period.start
        self.points = {at: point for at, point in points.items() if at in period}
        self.known = {
            at: point.value for at, point in self.points.items() if point.value is not None
        }
        self.mean = statistics.fmean(self.known.values()) if self.known else None
        self.peak = max(self.known.values(), default=None)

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
        # A burst is a group of high minutes separated by at most five minutes.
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


def _count_significance(
    events: float, expected: float, total: float | None, samples: float | None, stored_share: float
) -> Significance:
    stored_events = events * stored_share
    stored_expected = expected * stored_share
    chance = _SIGMAS * math.sqrt(stored_expected)
    if events >= expected:
        evidence = events if samples is None else min(events, samples)
        unit = "events" if samples is None else "observed events"
        moved = stored_events > stored_expected + chance
        outcome = "more than chance"
    else:
        evidence, unit = stored_expected, "expected observations"
        moved = stored_events < stored_expected - chance
        outcome = "fewer than chance explains"
    enough = evidence >= _MIN_EVENTS
    if not enough:
        outcome = f"under {_MIN_EVENTS} {unit}, too few to tell"
    elif not moved:
        outcome = "within what the previous hour explains"

    of_total = "" if total is None else f" over a total of {total:g}"
    observed = "" if samples is None else f" ({samples:g} observed samples in the incident)"
    return Significance(
        passed=enough and moved,
        events=events,
        total=total,
        expected=expected,
        samples=samples,
        reason=f"{events:g} events{of_total} against {expected:.1f} expected from the previous "
        f"hour{observed}: {outcome}",
    )


def _unknown(reason: str) -> Significance:
    return Significance(
        passed=None, events=None, total=None, expected=None, samples=None, reason=reason
    )


def _shown(value: float | None) -> str:
    return f"{value:.3g}" if value is not None else "unknown"
