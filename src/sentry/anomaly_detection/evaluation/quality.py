"""Identify series whose measurements cannot support detection."""

from collections.abc import Mapping
from statistics import median_high
from typing import NamedTuple

from sentry.anomaly_detection.contracts import Metric, SeriesKey
from sentry.anomaly_detection.evaluation.series import MinuteSeries, samples_key

BROKEN_ZERO_FRACTION = 0.5
MIN_ELIGIBLE_MINUTES = 30
MIN_SAMPLES_PER_MINUTE = 20.0


class P95Assessment(NamedTuple):
    """Assessed p95 series; those with too few sampled minutes to judge are in neither."""

    broken: dict[SeriesKey, str]  # Exclusion reason per series.
    healthy: set[SeriesKey]


def assess_p95_quality(series: Mapping[SeriesKey, MinuteSeries]) -> P95Assessment:
    """Sort p95 series with enough sampled minutes into broken and healthy."""
    assessment = P95Assessment(broken={}, healthy=set())
    for key, values_by_minute in series.items():
        if key.metric != Metric.P95_DURATION:
            continue
        samples_by_minute = series.get(samples_key(key), {})
        eligible_minutes: list[tuple[float, float]] = []
        for minute, value in values_by_minute.items():
            sample_count = samples_by_minute.get(minute)
            if (
                value is not None
                and sample_count is not None
                and sample_count >= MIN_SAMPLES_PER_MINUTE
            ):
                eligible_minutes.append((value, sample_count))
        if len(eligible_minutes) < MIN_ELIGIBLE_MINUTES:
            continue
        zero_fraction = sum(value == 0 for value, _ in eligible_minutes) / len(eligible_minutes)
        if zero_fraction < BROKEN_ZERO_FRACTION:
            assessment.healthy.add(key)
            continue
        median_samples = median_high(sample_count for _, sample_count in eligible_minutes)
        assessment.broken[key] = (
            f"p95 is 0ms in {zero_fraction:.0%} of minutes despite ~{median_samples:,.0f} "
            "sampled spans/min: durations aren't being measured (e.g. a frozen clock)"
        )
    return assessment
