"""Whether a series moved by more than chance since the hour before."""

from __future__ import annotations

import math
from collections.abc import Iterable

from sentry.anomaly_detection.inputs.measurements import SeriesQuery
from sentry.seer.anomaly_context.types import Significance
from sentry.seer.anomaly_context.windows import AnomalyWindows, MinuteReadings

_MIN_EVENTS = 10
_MIN_SAMPLES = 100
_SIGMAS = 3


def check_significance(
    series: SeriesQuery,
    readings: MinuteReadings,
    per: MinuteReadings | None,
    windows: AnomalyWindows,
) -> Significance:
    usable = [
        at
        for at, value in readings.values.items()
        if value is not None and (per is None or per.values.get(at))
    ]
    incident = [at for at in usable if at in windows.incident]
    before = [at for at in usable if at in windows.hour_before]
    aggregate = series["aggregate"]
    if not incident:
        return _unknown("no complete incident buckets with usable data")
    if aggregate == "failure_rate()":
        return _unknown(
            "failure_rate() does not report observed failure counts; compare failure counts per request"
        )
    if not aggregate.startswith("count"):
        if per is not None:
            return _unknown("the rate numerator is not a count")
        if any(readings.samples.get(at) is None for at in incident):
            return _unknown("the sample count was not reported")
        return _check_samples(_sum(readings.samples.get(at) for at in incident))
    if not before:
        return _unknown("no complete previous-hour buckets to compare with")

    events = _sum(readings.values[at] for at in incident)
    events_before = _sum(readings.values[at] for at in before)
    total = None
    if per is None:
        expected = events_before * len(incident) / len(before)
    else:
        if not series["per"]["aggregate"].startswith("count"):
            return _unknown("the rate denominator is not a count")
        total = _sum(per.values[at] for at in incident)
        expected = events_before * total / _sum(per.values[at] for at in before)

    if series["dataset"] != "spans" or aggregate == "count_sample()":
        return _check_count(events, expected, total=total)

    # A span count can be extrapolated from fewer stored spans, which are the real evidence.
    if any(readings.values[at] and readings.samples.get(at) is None for at in (*incident, *before)):
        return _unknown("the span count may be extrapolated and its sample count was not reported")
    samples = _sum(readings.samples.get(at) for at in incident)
    samples_before = _sum(readings.samples.get(at) for at in before)
    # The lower share of the two, so a change in sampling can't pass for a change in volume.
    stored_share = min(
        1.0,
        samples / events if events else 1.0,
        samples_before / events_before if events_before else 1.0,
    )
    return _check_count(events, expected, total=total, stored_share=stored_share, samples=samples)


def _check_count(
    events: float,
    expected: float,
    *,
    total: float | None,
    stored_share: float = 1.0,
    samples: float | None = None,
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


def _check_samples(samples: float) -> Significance:
    passed = samples >= _MIN_SAMPLES
    too_few = "" if passed else f", under {_MIN_SAMPLES}: too few to tell"
    return Significance(
        passed=passed,
        events=None,
        total=None,
        expected=None,
        samples=samples,
        reason=f"{samples:g} samples in the incident{too_few}",
    )


def _unknown(reason: str) -> Significance:
    return Significance(
        passed=None, events=None, total=None, expected=None, samples=None, reason=reason
    )


def _sum(values: Iterable[float | None]) -> float:
    return sum(value or 0 for value in values)
