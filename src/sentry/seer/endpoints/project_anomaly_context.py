"""Let Seer's evals read the anomaly context Sentry sends with a detector investigation."""

from __future__ import annotations

from datetime import UTC
from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.anomaly_detection.contracts import ChangeType, Metric, Signal
from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence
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


class SeriesQueryValidator(CamelSnakeSerializer[None]):
    dataset = serializers.ChoiceField(choices=["errors", "spans"])
    aggregate = serializers.CharField(max_length=200)
    query = serializers.CharField(allow_blank=True, trim_whitespace=False, max_length=4096)


class FiringSeriesValidator(SeriesQueryValidator):
    group_by = serializers.CharField(required=False, max_length=200)
    per = SeriesQueryValidator(required=False)


class EvidenceValidator(CamelSnakeSerializer[None]):
    signal = serializers.ChoiceField(choices=[signal.value for signal in Signal])
    change_type = serializers.ChoiceField(choices=[change.value for change in ChangeType])
    metric = serializers.ChoiceField(choices=[metric.value for metric in Metric])
    started_at = serializers.DateTimeField(default_timezone=UTC)
    actual = serializers.FloatField(required=False)
    expected = serializers.FloatField(required=False)
    confidence = serializers.FloatField(required=False)
    dimension_value = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False, max_length=1024
    )
    series = FiringSeriesValidator()

    def validate(self, attrs: dict[str, Any]) -> AnomalyEvidence:
        evidence = AnomalyEvidence(
            signal=Signal(attrs["signal"]),
            change_type=ChangeType(attrs["change_type"]),
            started_at=attrs["started_at"].isoformat(),
            metric=Metric(attrs["metric"]),
            series=attrs["series"],
        )
        if "actual" in attrs:
            evidence["actual"] = attrs["actual"]
        if "expected" in attrs:
            evidence["expected"] = attrs["expected"]
        if "confidence" in attrs:
            evidence["confidence"] = attrs["confidence"]
        if "dimension_value" in attrs:
            evidence["dimension_value"] = attrs["dimension_value"]
        return evidence


class AnomalyContextValidator(CamelSnakeSerializer[None]):
    # Empty means events without an environment, as in the investigation input.
    environment = serializers.CharField(allow_blank=True, trim_whitespace=False, max_length=200)
    evidence = EvidenceValidator()


class AnomalyContextPermission(ProjectPermission):
    # POST carries the evidence. Everything it does is a read.
    scope_map = {"POST": OrganizationPermission.scope_map["GET"]}


@cell_silo_endpoint
class ProjectAnomalyContextEndpoint(ProjectEndpoint):
    owner = ApiOwner.ML_AI
    publish_status = {"POST": ApiPublishStatus.PRIVATE}
    permission_classes = (AnomalyContextPermission,)
    read_only_methods = READ_ONLY_METHODS | {"POST"}

    @extend_schema(request=AnomalyContextValidator)
    def post(self, request: Request, project: Project) -> Response:
        """
        Return the `anomalyContext` a detector investigation would start with for this
        evidence, or null when Sentry would start it without one.

        Seer's evals build an anomaly by hand, with no detector to start the investigation.
        """
        organization = project.organization
        if not features.has("organizations:investigations", organization, actor=request.user):
            return Response({"detail": "Investigations are unavailable."}, status=404)
        validator = AnomalyContextValidator(data=request.data)
        if not validator.is_valid():
            return Response({"detail": validator.errors}, status=400)
        context = get_anomaly_context(
            organization=organization,
            project=project,
            access=request.access,
            environment=validator.validated_data["environment"],
            evidence=validator.validated_data["evidence"],
        )
        return Response(
            {
                "anomalyContext": convert_dict_key_case(context, snake_to_camel_case)
                if context is not None
                else None
            }
        )
