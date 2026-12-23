"""The keys and the maths match getsentry/seer src/seer/mcp/sentry_lib/anomaly.py: its agents can
call that for a series that isn't here, and then read both side by side."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, NotRequired, TypedDict

from sentry.anomaly_detection.inputs.measurements import SeriesQuery


class MeasuredSeries(SeriesQuery):
    # The row of `group_by` that is measured. Empty means events without the field.
    dimension_value: NotRequired[str]


class Significance(TypedDict):
    passed: bool | None  # None when the readings can't tell.
    events: float | None
    total: float | None  # A rate's denominator.
    expected: float | None
    samples: float | None
    reason: str


class Burst(TypedDict):
    at: str
    peak: float
    samples: float | None


class EarlierBursts(TypedDict):
    count: int
    largest: Burst | None
    latest: list[Burst]  # Oldest first.
    typical_minute: float
    minutes_with_data: int


class SeriesComparison(TypedDict):
    series: MeasuredSeries
    ok: bool
    summary: str
    error: str | None
    incident_values: list[float | None]
    incident_mean: float | None
    incident_peak: float | None
    last_15m_mean: float | None
    last_15m_samples: float | None
    baseline_mean: float | None
    baseline_p95: float | None
    baseline_max: float | None
    day_before_mean: float | None
    day_before_peak: float | None
    earlier_bursts: EarlierBursts | None
    ratio_to_baseline_mean: float | None
    significance: Significance | None


class BreakdownRow(TypedDict):
    value: str | int | float | None
    incident: int
    incidentShare: float
    baseline: int | None  # None when the value may only have ranked too low to be read.
    baselineShare: float | None


class Breakdown(TypedDict):
    field: str
    ok: bool
    summary: str
    error: str | None
    rows: list[BreakdownRow]


class NearbyDeploy(TypedDict):
    release: str
    environment: str | None
    at: str
    minutesBeforeStart: float
    projects: list[str]


class NearbyRelease(TypedDict):
    version: str
    at: str
    deploys: int
    minutesBeforeStart: float


class NearbyReleases(TypedDict):
    near: list[NearbyRelease]
    latest: str | None


class FlagChange(TypedDict):
    flag: str
    action: str
    at: str
    by: str | None
    incidentErrorsWithFlag: int | None


class NewIssue(TypedDict):
    id: str
    shortId: str | None
    title: str
    culprit: str | None
    firstSeen: str | None
    count: str
    userCount: int


type LookupName = Literal["deploys", "releases", "feature_flags", "new_issues"]


class Lookup(TypedDict):
    name: LookupName
    ok: bool
    summary: str
    error: str | None
    result: (
        Sequence[NearbyDeploy] | NearbyReleases | Sequence[FlagChange] | Sequence[NewIssue] | None
    )


class AnomalyContext(TypedDict):
    organization_id_or_slug: str
    incident_start: str
    incident_end: str
    baseline_start: str
    series: list[SeriesComparison]
    lookups: list[Lookup]
    breakdowns: list[Breakdown]
