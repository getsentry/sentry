from __future__ import annotations

import hashlib
from datetime import timedelta
from typing import Any, Literal, NamedTuple, NotRequired, TypedDict

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.anomaly_detection.contracts import (
    ExpectedValue,
    Metric,
    Minute,
    SeriesKey,
    Signal,
    as_minute,
    hour_of,
)
from sentry.anomaly_detection.endpoints import SeriesQuerySerializer
from sentry.anomaly_detection.evaluation.baseline import MINUTE, Baseline
from sentry.anomaly_detection.evaluation.deviations import DeviationTracker, SeriesState
from sentry.anomaly_detection.evaluation.series import build
from sentry.anomaly_detection.inputs.measurements import collect
from sentry.anomaly_detection.inputs.shapes import day_of
from sentry.anomaly_detection.inputs.shapes import load as load_shapes
from sentry.anomaly_detection.schedule import FEATURE
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.workflow_engine.caches import CacheMapping

# Minutes shown before the detection, so the display starts from normal behaviour.
BEFORE_DETECTION = timedelta(minutes=12)
# Most minutes shown from the display start, capped at the latest closed minute.
MAX_DISPLAY = timedelta(minutes=90)
# Minutes replayed before the display, so the baseline has history to judge the first one.
# One baseline window: expected values need at least min_points of the hour before.
WARMUP = timedelta(minutes=60)
# The evaluator judges a minute once it has closed and its data has landed.
SETTLE = timedelta(minutes=2)
# Snuba metrics retention bounds how far back a replay can collect.
MAX_AGE = timedelta(days=90)
CACHE_TTL = 150


class _EvalCacheKey(NamedTuple):
    org_id: int
    digest: str


_evaluation_cache = CacheMapping[_EvalCacheKey, "EvaluationResponse"](
    lambda k: f"v1:{k.org_id}:{k.digest}",
    namespace="anomaly-detection:evaluation",
    ttl_seconds=CACHE_TTL,
)


class EvaluationQuerySerializer(SeriesQuerySerializer):
    detectedAt = serializers.DateTimeField()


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


class OpenResponse(TypedDict):
    timestamp: str
    startedAt: str
    series: SeriesResponse
    changeType: str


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
    opens: list[OpenResponse]


@cell_silo_endpoint
class OrganizationAnomalyDetectionEvaluationEndpoint(OrganizationEndpoint):
    """Re-evaluate one series around a detection by replaying deviation processing over
    Snuba metrics, minute by minute.

    The evaluation starts cold from current Snuba data, so it can differ from what the
    live evaluator saw. Daily shapes are only kept for a couple of days; older evaluations
    run without seasonality (see `shapesStatus`).
    """

    owner = ApiOwner.ISSUES
    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    @extend_schema(parameters=[EvaluationQuerySerializer])
    def get(self, request: Request, organization: Organization) -> Response:
        if not features.has(FEATURE, organization, actor=request.user):
            raise ResourceDoesNotExist
        query = EvaluationQuerySerializer(data=request.GET)
        query.is_valid(raise_exception=True)
        params = query.validated_data
        # Raises PermissionDenied without access to the project.
        (project,) = self.get_projects(request, organization, project_ids={params["projectId"]})
        key = SeriesKey(
            project.id,
            params["environment"],
            Signal(params["signal"]),
            Metric(params["metric"]),
            params["dimensionValue"],
        )

        now = timezone.now()
        detected_at = params["detectedAt"]
        last_closed = as_minute(now.replace(second=0, microsecond=0)) - SETTLE
        if detected_at > now:
            raise ValidationError({"detectedAt": "Must not be in the future."})
        if detected_at < now - MAX_AGE:
            raise ValidationError({"detectedAt": "Must be within the last 90 days."})
        anchor = as_minute(detected_at.replace(second=0, microsecond=0))
        display_start = min(anchor, last_closed) - BEFORE_DETECTION
        end = min(last_closed, display_start + MAX_DISPLAY)

        digest = hashlib.sha1(repr((key, display_start, end)).encode()).hexdigest()
        cache_key = _EvalCacheKey(organization.id, digest)
        result = _evaluation_cache.get(cache_key)
        if result is None:
            result = replay(organization, project, key, display_start, end)
            if result is not None:
                _evaluation_cache.set(cache_key, result)
        if result is None:
            raise ResourceDoesNotExist
        return Response(result)


class _RecordingTracker(DeviationTracker):
    """A DeviationTracker that keeps the expectation each series was judged against."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.expectations: dict[SeriesKey, ExpectedValue | None] = {}
        super().__init__(*args, **kwargs)

    def _baseline_expectation(
        self, key: SeriesKey, state: SeriesState, minute: Minute
    ) -> ExpectedValue | None:
        expectation = super()._baseline_expectation(key, state, minute)
        self.expectations[key] = expectation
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
    """Replay the project's deviation tracker up to `end` and record `key` from
    `display_start`. None when the series has no measurements in the window."""
    fetch_start = display_start - WARMUP
    rows = collect(organization, [project], fetch_start, end, "1m")
    series = build(rows)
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
    opens: list[OpenResponse] = []
    minute = fetch_start
    while minute < end:
        if minute.minute == 0:
            tracker.update_quality_exclusions(minute, project_id=project.id)
            tracker.prune_ratio_priors(hour_of(minute), project_id=project.id)
        tracker.expectations.clear()
        actions = tracker.step(minute)
        if minute >= display_start:
            for kind, episode in actions:
                if kind == "open":
                    opens.append(
                        {
                            "timestamp": minute.isoformat(),
                            "startedAt": episode.start.isoformat(),
                            "series": _series(episode.series_key),
                            "changeType": str(episode.change_type),
                        }
                    )
            event = next((kind for kind, episode in actions if episode.series_key == key), None)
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
        "opens": opens,
    }


def _minute(
    tracker: _RecordingTracker, key: SeriesKey, minute: Minute, event: str | None
) -> MinuteResponse:
    actual = tracker.series[key].get(minute)
    expectation = tracker.expectations.get(key)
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
