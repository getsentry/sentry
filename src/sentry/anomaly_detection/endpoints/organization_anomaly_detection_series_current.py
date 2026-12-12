from __future__ import annotations

from typing import NotRequired, TypedDict

from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.anomaly_detection.checkpoint.codec import decode
from sentry.anomaly_detection.contracts import Metric, SeriesKey, Signal
from sentry.anomaly_detection.endpoints import SeriesQuerySerializer
from sentry.anomaly_detection.evaluation.deviations import SeriesState
from sentry.anomaly_detection.schedule import FEATURE
from sentry.anomaly_detection.state import get_state
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.models.organization import Organization


class MinuteValueResponse(TypedDict):
    timestamp: str
    actual: float | None


class EpisodeResponse(TypedDict):
    changeType: str
    startedAt: str
    detectedAt: str | None
    actual: float
    expected: float
    confidence: float
    peakRatio: float


class SeriesCurrentResponse(TypedDict):
    series: dict[str, str]
    evaluatedTo: str
    watched: bool
    changeType: str | None
    direction: str | None
    quorumRequired: int | None
    quorumWindow: int | None
    flaggedCount: int
    episodeOpen: bool
    episode: NotRequired[EpisodeResponse]
    minutes: list[MinuteValueResponse]


@cell_silo_endpoint
class OrganizationAnomalyDetectionSeriesCurrentEndpoint(OrganizationEndpoint):
    """Live series data from the evaluator checkpoint: recent minute values and
    current detection state."""

    owner = ApiOwner.ISSUES
    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    @extend_schema(parameters=[SeriesQuerySerializer])
    def get(self, request: Request, organization: Organization) -> Response:
        if not features.has(FEATURE, organization, actor=request.user):
            raise ResourceDoesNotExist

        query = SeriesQuerySerializer(data=request.GET)
        query.is_valid(raise_exception=True)
        params = query.validated_data

        (project,) = self.get_projects(request, organization, project_ids={params["projectId"]})

        key = SeriesKey(
            project.id,
            params["environment"],
            Signal(params["signal"]),
            Metric(params["metric"]),
            params["dimensionValue"],
        )

        state = get_state(organization.id)
        if state is None:
            raise ResourceDoesNotExist

        checkpoint = decode(state.checkpoint)
        if checkpoint is None:
            raise ResourceDoesNotExist

        points = checkpoint.series.get(key)
        if points is None:
            raise ResourceDoesNotExist

        rule = checkpoint.state.deviations.watched_rules.get(key)
        series_state = checkpoint.state.deviations.series_states.get(key)

        minutes: list[MinuteValueResponse] = [
            {"timestamp": minute.isoformat(), "actual": value}
            for minute, value in sorted(points.items())
        ]

        body: SeriesCurrentResponse = {
            "series": {
                "signal": str(key.signal),
                "metric": str(key.metric),
                "dimensionValue": key.dim_value,
                "environment": key.env,
            },
            "evaluatedTo": state.next_minute.isoformat(),
            "watched": rule is not None,
            "changeType": str(rule.change_type) if rule else None,
            "direction": rule.direction if rule else None,
            "quorumRequired": rule.open_quorum.required_minutes if rule else None,
            "quorumWindow": rule.open_quorum.window_minutes if rule else None,
            "flaggedCount": _flagged_count(series_state),
            "episodeOpen": bool(series_state and series_state.active_episode is not None),
            "minutes": minutes,
        }

        if series_state and series_state.active_episode is not None:
            ep = series_state.active_episode
            body["episode"] = {
                "changeType": str(ep.change_type),
                "startedAt": ep.start.isoformat(),
                "detectedAt": ep.detected_at.isoformat() if ep.detected_at else None,
                "actual": ep.actual,
                "expected": ep.expected,
                "confidence": ep.confidence,
                "peakRatio": ep.peak_ratio,
            }

        return Response(body)


def _flagged_count(series_state: SeriesState | None) -> int:
    if series_state is None:
        return 0
    return sum(check.is_flagged for check in series_state.recent_minutes)
