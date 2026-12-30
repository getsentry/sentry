"""Let Seer's evals read the input Sentry starts a detector investigation with."""

from __future__ import annotations

from datetime import UTC
from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.anomaly_detection.contracts import ChangeType, Metric, SeriesKey, Signal
from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence
from sentry.anomaly_detection.inputs.measurements import series_query
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import READ_ONLY_METHODS, cell_silo_endpoint
from sentry.api.bases.organization import OrganizationPermission
from sentry.api.bases.project import ProjectEndpoint, ProjectPermission
from sentry.api.serializers.rest_framework.base import (
    CamelSnakeSerializer,
    convert_dict_key_case,
    snake_to_camel_case,
)
from sentry.models.project import Project
from sentry.seer.anomaly_context.context import get_anomaly_context


class FiringValidator(CamelSnakeSerializer[None]):
    """What the detector would have reported. Sentry adds the query it measures the signal with."""

    # Empty means events without an environment, as in the investigation input.
    environment = serializers.CharField(allow_blank=True, trim_whitespace=False, max_length=200)
    signal = serializers.ChoiceField(choices=[signal.value for signal in Signal])
    metric = serializers.ChoiceField(choices=[metric.value for metric in Metric])
    change_type = serializers.ChoiceField(choices=[change.value for change in ChangeType])
    started_at = serializers.DateTimeField(default_timezone=UTC)
    # The endpoint, database, domain, release or issue that moved, for a sliced signal.
    dimension_value = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False, max_length=1024
    )


def _evidence(project: Project, firing: dict[str, Any]) -> AnomalyEvidence:
    key = SeriesKey(
        project_id=project.id,
        env=firing["environment"],
        signal=Signal(firing["signal"]),
        metric=Metric(firing["metric"]),
        dim_value=firing.get("dimension_value", ""),
    )
    evidence = AnomalyEvidence(
        signal=key.signal,
        change_type=ChangeType(firing["change_type"]),
        started_at=firing["started_at"].isoformat(),
        metric=key.metric,
        series=series_query(key),
    )
    if key.dim_value:
        evidence["dimension_value"] = key.dim_value
    return evidence


class AnomalyContextPermission(ProjectPermission):
    # POST carries the evidence. Everything it does is a read.
    scope_map = {"POST": OrganizationPermission.scope_map["GET"]}


@cell_silo_endpoint
class ProjectAnomalyContextEndpoint(ProjectEndpoint):
    owner = ApiOwner.ML_AI
    publish_status = {"POST": ApiPublishStatus.PRIVATE}
    permission_classes = (AnomalyContextPermission,)
    read_only_methods = READ_ONLY_METHODS | {"POST"}

    @extend_schema(request=FiringValidator)
    def post(self, request: Request, project: Project) -> Response:
        """
        Return the input a detector investigation would start with if the detector had
        reported this change, without starting one.

        Seer's evals have no detector. They add the detector's own fields (its id, the
        anomaly's key, urgency and detection time) and run the workflow on the result.
        """
        organization = project.organization
        if not features.has("organizations:investigations", organization, actor=request.user):
            return Response({"detail": "Investigations are unavailable."}, status=404)
        validator = FiringValidator(data=request.data)
        if not validator.is_valid():
            return Response({"detail": validator.errors}, status=400)
        firing = validator.validated_data
        try:
            evidence = _evidence(project, firing)
        except KeyError:
            return Response(
                {"detail": "The detector does not measure this signal with this metric."},
                status=400,
            )
        context = get_anomaly_context(
            organization=organization,
            project=project,
            access=request.access,
            environment=firing["environment"],
            evidence=evidence,
        )
        return Response(
            {
                "type": "anomaly",
                "projectIds": [project.id],
                "environment": firing["environment"],
                "evidence": convert_dict_key_case(evidence, snake_to_camel_case),
                "anomalyContext": convert_dict_key_case(context, snake_to_camel_case)
                if context is not None
                else None,
            }
        )
