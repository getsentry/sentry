"""Compares one series' incident with the hour before and the day before."""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from datetime import timedelta

from sentry.anomaly_detection.contracts import Minute
from sentry.seer.anomaly_context.significance import check_significance
from sentry.seer.anomaly_context.types import (
    Burst,
    EarlierBursts,
    MeasuredSeries,
    SeriesComparison,
)
from sentry.seer.anomaly_context.windows import (
    ONE_MINUTE,
    AnomalyWindows,
    MinuteReadings,
    Period,
    iso,
)

# The share of the incident's peak an earlier burst must reach to count.
_BURST_SHARE = 0.8
# A longer gap between high minutes starts a new burst.
_BURST_GAP = timedelta(minutes=5)
_LATEST_BURSTS = 5


def compare(
    series: MeasuredSeries,
    readings: MinuteReadings,
    per: MinuteReadings | None,
    windows: AnomalyWindows,
    *,
    label: str,
) -> SeriesComparison:
    readings = readings.complete()
    per = per.complete() if per is not None else None
    points = readings if per is None else _divide(readings, per)

    incident = points.known(windows.incident)
    hour_before = points.known(windows.hour_before)
    day_before = points.known(windows.day_before)
    incident_mean = _mean(incident)
    baseline_mean = _mean(hour_before)
    comparison = SeriesComparison(
        series=series,
        ok=True,
        summary="",
        error=None,
        incident_values=_every_minute(points, windows.incident),
        incident_mean=incident_mean,
        incident_peak=max(incident, default=None),
        last_15m_mean=_mean(points.known(windows.recent)),
        last_15m_samples=_samples(points, windows.recent),
        baseline_mean=baseline_mean,
        baseline_p95=_p95(hour_before),
        baseline_max=max(hour_before, default=None),
        day_before_mean=_mean(day_before),
        day_before_peak=max(day_before, default=None),
        earlier_bursts=_earlier_bursts(points, windows),
        ratio_to_baseline_mean=incident_mean / baseline_mean
        if baseline_mean and incident_mean is not None
        else None,
        significance=check_significance(series, readings, per, windows),
    )
    comparison["summary"] = f"{label} per minute: {_summarize(comparison)}"
    return comparison


def failed_comparison(series: MeasuredSeries, error: str) -> SeriesComparison:
    return SeriesComparison(
        series=series,
        ok=False,
        summary="",
        error=error,
        incident_values=[],
        incident_mean=None,
        incident_peak=None,
        last_15m_mean=None,
        last_15m_samples=None,
        baseline_mean=None,
        baseline_p95=None,
        baseline_max=None,
        day_before_mean=None,
        day_before_peak=None,
        earlier_bursts=None,
        ratio_to_baseline_mean=None,
        significance=None,
    )


def _divide(readings: MinuteReadings, per: MinuteReadings) -> MinuteReadings:
    """The rate per minute, whose samples are its denominator's."""
    return MinuteReadings(
        values={
            at: value / divisor if value is not None and (divisor := per.values.get(at)) else None
            for at, value in readings.values.items()
        },
        samples={at: per.samples.get(at) for at in readings.values},
    )


def _every_minute(points: MinuteReadings, period: Period) -> list[float | None]:
    """The values from the first reading to the last. A minute without one is None, so the
    readings around it don't look consecutive."""
    read = [at for at in points.values if at in period]
    if not read:
        return []
    first = min(read)
    count = (max(read) - first) // ONE_MINUTE + 1
    return [points.values.get(Minute(first + index * ONE_MINUTE)) for index in range(count)]


def _samples(points: MinuteReadings, period: Period) -> float | None:
    counts = [
        samples
        for at, samples in points.samples.items()
        if at in period and samples is not None and points.values.get(at) is not None
    ]
    return sum(counts) if counts else None


def _earlier_bursts(points: MinuteReadings, windows: AnomalyWindows) -> EarlierBursts | None:
    earlier = points.known(windows.preceding_day)
    incident = points.known(windows.incident)
    if not earlier or not incident:
        return None
    typical = statistics.median(earlier)
    high = max(incident) * _BURST_SHARE
    # A drop has no peak to look for, and most of the day would match a peak this ordinary.
    if typical >= high:
        return None
    groups: list[list[Burst]] = []
    previous: Minute | None = None
    for at, value in sorted(points.values.items()):
        if at not in windows.preceding_day or value is None or value < high:
            continue
        if previous is None or at - previous > _BURST_GAP:
            groups.append([])
        groups[-1].append(Burst(at=iso(at), peak=value, samples=points.samples.get(at)))
        previous = at
    bursts = [max(group, key=lambda burst: burst["peak"]) for group in groups]
    return EarlierBursts(
        count=len(bursts),
        largest=max(bursts, key=lambda burst: burst["peak"], default=None),
        latest=bursts[-_LATEST_BURSTS:],
        typical_minute=typical,
        minutes_with_data=len(earlier),
    )


def _summarize(comparison: SeriesComparison) -> str:
    samples = comparison["last_15m_samples"]
    over = f" over {_shown(samples)} samples" if samples is not None else ""
    significance = comparison["significance"]
    return (
        f"incident mean {_shown(comparison['incident_mean'])}, "
        f"peak {_shown(comparison['incident_peak'])}, "
        f"last 15 min mean {_shown(comparison['last_15m_mean'])}{over}; "
        f"previous hour mean {_shown(comparison['baseline_mean'])}, "
        f"p95 {_shown(comparison['baseline_p95'])}, max {_shown(comparison['baseline_max'])}; "
        f"same window 24h earlier mean {_shown(comparison['day_before_mean'])}, "
        f"peak {_shown(comparison['day_before_peak'])}; "
        f"{_describe_bursts(comparison['earlier_bursts'])}; "
        f"significance: {significance['reason'] if significance else 'unknown'}"
    )


def _describe_bursts(bursts: EarlierBursts | None) -> str:
    if bursts is None:
        return (
            "earlier bursts in the 24h before: not compared (no earlier data, or the incident "
            "does not rise well above the typical minute)"
        )
    measured = (
        f"typical minute {_shown(bursts['typical_minute'])}, {bursts['minutes_with_data']} of 1440 "
        "minutes with data"
    )
    largest = bursts["largest"]
    if largest is None:
        return f"no earlier burst this high in the 24h before ({measured})"
    latest = ", ".join(f"{_shown(burst['peak'])} at {burst['at']}" for burst in bursts["latest"])
    return (
        f"{bursts['count']} earlier bursts about this high or higher in the 24h before; largest "
        f"{_shown(largest['peak'])} at {largest['at']}; latest {latest} ({measured})"
    )


def _mean(values: Sequence[float]) -> float | None:
    return statistics.fmean(values) if values else None


def _p95(values: Sequence[float]) -> float | None:
    return sorted(values)[round(0.95 * (len(values) - 1))] if values else None


def _shown(value: float | None) -> str:
    return f"{value:.3g}" if isinstance(value, float) else str(value)
