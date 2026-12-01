"""Identify series whose measurements cannot support detection."""

from collections.abc import Mapping

from sentry.anomaly_detection.contracts import Metric, SeriesKey
from sentry.anomaly_detection.evaluation.series import Series, samples_key

BROKEN_ZERO_FRACTION = 0.5
MIN_ELIGIBLE_MINUTES = 30
MIN_SAMPLES_PER_MINUTE = 20.0


def assess_p95_quality(series: Mapping[SeriesKey, Series]) -> dict[SeriesKey, str | None]:
    """Return an exclusion reason or None for assessed p95 series; omit under-sampled ones."""
    assessments: dict[SeriesKey, str | None] = {}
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
        assessments[key] = None
        if zero_fraction >= BROKEN_ZERO_FRACTION:
            median_samples = sorted(sample_count for _, sample_count in eligible_minutes)[
                len(eligible_minutes) // 2
            ]
            assessments[key] = (
                f"p95 is 0ms in {zero_fraction:.0%} of minutes despite ~{median_samples:,.0f} "
                "sampled spans/min: durations aren't being measured (e.g. a frozen clock)"
            )
    return assessments
