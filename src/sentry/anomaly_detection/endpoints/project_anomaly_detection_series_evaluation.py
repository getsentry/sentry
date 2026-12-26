from __future__ import annotations

import hashlib
from datetime import timedelta
from typing import NamedTuple

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.anomaly_detection.contracts import as_minute
from sentry.anomaly_detection.endpoints import SeriesQuerySerializer
from sentry.anomaly_detection.endpoints.series_replay import WARMUP, EvaluationResponse, replay
from sentry.anomaly_detection.schedule import FEATURE
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.models.project import Project
from sentry.workflow_engine.caches import CacheMapping

# Minutes shown before the detection, so the display starts from normal behaviour.
BEFORE_DETECTION = timedelta(minutes=12)
# Most minutes shown from the display start, capped at the latest closed minute.
MAX_DISPLAY = timedelta(minutes=90)
# The evaluator judges a minute once it has closed and its data has landed.
SETTLE = timedelta(minutes=2)
# Snuba metrics retention bounds how far back a replay can collect.
MAX_AGE = timedelta(days=90)
CACHE_TTL = 150


class _EvalCacheKey(NamedTuple):
    org_id: int
    digest: str


_evaluation_cache = CacheMapping[_EvalCacheKey, EvaluationResponse](
    lambda k: f"v1:{k.org_id}:{k.digest}",
    namespace="anomaly-detection:evaluation",
    ttl_seconds=CACHE_TTL,
)


class EvaluationQuerySerializer(SeriesQuerySerializer):
    detectedAt = serializers.DateTimeField()


@cell_silo_endpoint
class ProjectAnomalyDetectionSeriesEvaluationEndpoint(ProjectEndpoint):
    """Re-evaluate one series around a detection by replaying deviation processing over
    Snuba metrics, minute by minute.

    The evaluation starts cold from current Snuba data, so it can differ from what the
    live evaluator saw. Daily shapes are only kept for a couple of days; older evaluations
    run without seasonality (see `shapesStatus`). Rate shifts aren't replayed, so an episode only
    they found doesn't show up here.
    """

    owner = ApiOwner.ISSUES
    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    @extend_schema(parameters=[EvaluationQuerySerializer])
    def get(self, request: Request, project: Project) -> Response:
        organization = project.organization
        if not features.has(FEATURE, organization, actor=request.user):
            raise ResourceDoesNotExist
        query = EvaluationQuerySerializer(data=request.GET)
        query.is_valid(raise_exception=True)
        key = query.series_key(project)

        now = timezone.now()
        detected_at = query.validated_data["detectedAt"]
        last_closed = as_minute(now.replace(second=0, microsecond=0)) - SETTLE
        if detected_at > now:
            raise ValidationError({"detectedAt": "Must not be in the future."})
        anchor = as_minute(detected_at.replace(second=0, microsecond=0))
        display_start = min(anchor, last_closed) - BEFORE_DETECTION
        # The replay collects from before the display, so that is what must be retained.
        if display_start - WARMUP < now - MAX_AGE:
            raise ValidationError(
                {"detectedAt": "Must be within the last 90 days, less the replay warmup."}
            )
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
