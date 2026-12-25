"""Define the `anomalyContext` payload shared with Seer's `get_anomaly_context` tool.

`AnomalyContext` groups series comparisons, event breakdowns and nearby changes.
Each entry has an `ok` flag so Seer can tell a failed read from an empty result.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, TypedDict

from sentry.anomaly_detection.inputs.measurements import SeriesQuery


class ContextSeries(SeriesQuery, total=False):
    """An ADv2 query with the selected value for a grouped series."""

    dimension_value: str


class ReadFailure(TypedDict):
    ok: Literal[False]
    error: str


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
    series: ContextSeries
    ok: Literal[True]
    summary: str
    error: None
    incident_values: list[float | None]
    incident_mean: float | None
    incident_peak: float | None
    last_15m_mean: float | None
    last_15m_samples: float | None
    baseline_mean: float | None
    baseline_p95: float | None
    baseline_max: float | None
    preceding_24h_mean: float | None
    preceding_24h_peak: float | None
    earlier_bursts: EarlierBursts | None
    ratio_to_baseline_mean: float | None
    significance: Significance


class FailedComparison(ReadFailure):
    series: ContextSeries


class BreakdownRow(TypedDict):
    value: str | int | float | None
    incident: int
    incidentShare: float
    baseline: int | None  # None when the value may only have ranked too low to be read.
    baselineShare: float | None


class Breakdown(TypedDict):
    field: str
    ok: Literal[True]
    summary: str
    error: None
    rows: list[BreakdownRow]


class FailedBreakdown(ReadFailure):
    field: str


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


type LookupResult = (
    Sequence[NearbyDeploy] | NearbyReleases | Sequence[FlagChange] | Sequence[NewIssue]
)


class Lookup(TypedDict):
    name: LookupName
    ok: Literal[True]
    summary: str
    error: None
    result: LookupResult


class FailedLookup(ReadFailure):
    name: LookupName


class AnomalyContext(TypedDict):
    organization_id_or_slug: str
    incident_start: str
    incident_end: str
    baseline_start: str
    series: list[SeriesComparison | FailedComparison]
    lookups: list[Lookup | FailedLookup]
    breakdowns: list[Breakdown | FailedBreakdown]
