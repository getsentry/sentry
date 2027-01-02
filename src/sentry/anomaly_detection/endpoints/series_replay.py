"""Replays the deviation tracker over Snuba metrics to show how one series was judged."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal, NotRequired, TypedDict

import sentry_sdk
from rest_framework.exceptions import APIException

from sentry.anomaly_detection.contracts import ExpectedValue, Minute, SeriesKey, hour_of
from sentry.anomaly_detection.evaluation.baseline import MINUTE, Baseline
from sentry.anomaly_detection.evaluation.deviations import DeviationTracker, SeriesState
from sentry.anomaly_detection.evaluation.series import build
from sentry.anomaly_detection.frame import MINUTELY
from sentry.anomaly_detection.inputs.measurements import IncompleteCollection, collect
from sentry.anomaly_detection.inputs.shapes import day_of
from sentry.anomaly_detection.inputs.shapes import load as load_shapes
from sentry.api.utils import handle_query_errors
from sentry.models.organization import Organization
from sentry.models.project import Project

# Minutes replayed before the display, so the baseline has history to judge the first one.
# One baseline window: expected values need at least min_points of the hour before.
WARMUP = timedelta(minutes=60)


class SeriesResponse(TypedDict):
    signal: str
    metric: str
    dimensionValue: str
    environment: str


class MinuteResponse(TypedDict):
    timestamp: str
    actual: float | None
    expected: float | None
    lower: float | None
    upper: float | None
    zscore: float | None
    ratio: float | None
    flagged: bool
    quorumCount: int
    episodeOpen: bool
    event: NotRequired[str]


class EvaluationResponse(TypedDict):
    series: SeriesResponse
    watched: bool
    changeType: str | None
    direction: str | None
    quorumRequired: int | None
    quorumWindow: int | None
    zscoreThreshold: float
    minChangeRatio: float
    # Whether the replay had daily shapes; without them it ran without seasonality.
    shapesStatus: Literal["available", "unavailable"]
    displayStart: str
    replayedTo: str
    minutes: list[MinuteResponse]


class _RecordingTracker(DeviationTracker):
    """A DeviationTracker that keeps the expectation the last series was judged against."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.expectation: ExpectedValue | None = None
        super().__init__(*args, **kwargs)

    def _baseline_expectation(
        self, key: SeriesKey, state: SeriesState, minute: Minute
    ) -> ExpectedValue | None:
        expectation = super()._baseline_expectation(key, state, minute)
        self.expectation = expectation
        return expectation

    def ratio_prior(self, key: SeriesKey, minute: Minute) -> float:
        return self._ratio_prior(key, minute)


def replay(
    organization: Organization,
    project: Project,
    key: SeriesKey,
    display_start: Minute,
    end: Minute,
) -> EvaluationResponse | None:
    """Replay detection on `key` up to `end` and record it from `display_start`.

    None when the series has no measurements in the window.
    """
    fetch_start = display_start - WARMUP
    # Only `key` is judged, but judging it can read others, like its sample or request counts.
    with handle_query_errors():
        try:
            frames = collect(organization, [project], fetch_start, end, MINUTELY)
        except IncompleteCollection as error:
            sentry_sdk.capture_exception(error)
            raise APIException("The measurements for this replay could not be fully collected.")
    series = build(frames)
    if key not in series:
        return None
    # `end` is exclusive. The last replayed minute's shapes also cover the day before it, so
    # they span the whole window; at midnight, `end` is on a day whose shapes may not exist yet.
    shapes = load_shapes(organization.id, day_of(end - MINUTE))
    shapes_available = shapes is not None and project.id in shapes.projects
    tracker = _RecordingTracker(
        series, Baseline(shapes.series if shapes is not None and shapes_available else {})
    )

    minutes: list[MinuteResponse] = []
    minute = fetch_start
    while minute < end:
        if minute.minute == 0:
            tracker.update_quality_exclusions(minute, project_id=project.id)
            tracker.prune_ratio_priors(hour_of(minute), project_id=project.id)
        tracker.expectation = None
        # Looked up each minute: a quality check can stop or restart watching the series.
        rule = tracker.state.watched_rules.get(key)
        action = tracker.step_series(key, rule, minute) if rule else None
        if minute >= display_start:
            event = action[0] if action else None
            minutes.append(_minute(tracker, key, minute, event))
        minute += MINUTE

    rule = tracker.state.watched_rules.get(key)
    return {
        "series": _series(key),
        "watched": rule is not None,
        "changeType": str(rule.change_type) if rule else None,
        "direction": rule.direction if rule else None,
        "quorumRequired": rule.open_quorum.required_minutes if rule else None,
        "quorumWindow": rule.open_quorum.window_minutes if rule else None,
        "zscoreThreshold": tracker.baseline.cfg.k,
        "minChangeRatio": tracker.config.min_change_ratio,
        "shapesStatus": "available" if shapes_available else "unavailable",
        "displayStart": display_start.isoformat(),
        "replayedTo": end.isoformat(),
        "minutes": minutes,
    }


def _minute(
    tracker: _RecordingTracker, key: SeriesKey, minute: Minute, event: str | None
) -> MinuteResponse:
    actual = tracker.series[key].get(minute)
    expectation = tracker.expectation
    state = tracker.state.series_states.get(key)
    recent = state.recent_minutes if state else ()
    last = recent[-1] if recent else None
    row: MinuteResponse = {
        "timestamp": minute.isoformat(),
        "actual": actual,
        "expected": None,
        "lower": None,
        "upper": None,
        "zscore": None,
        "ratio": None,
        "flagged": bool(last and last.minute == minute and last.is_flagged),
        "quorumCount": sum(check.is_flagged for check in recent),
        "episodeOpen": bool(state and state.active_episode is not None),
    }
    if expectation is not None:
        row["expected"] = expectation.expected
        row["lower"] = expectation.lower
        row["upper"] = expectation.upper
        if actual is not None:
            prior = tracker.ratio_prior(key, minute)
            row["zscore"] = expectation.zscore(actual)
            row["ratio"] = (actual + prior) / (expectation.expected + prior)
    if event is not None:
        row["event"] = event
    return row


def _series(key: SeriesKey) -> SeriesResponse:
    return {
        "signal": str(key.signal),
        "metric": str(key.metric),
        "dimensionValue": key.dim_value,
        "environment": key.env,
    }
