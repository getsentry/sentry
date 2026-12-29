"""Read anomaly context for follow-up comparisons in a Seer investigation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.anomaly_detection.contracts import Metric
from sentry.anomaly_detection.inputs.measurements import (
    AGGREGATES,
    ERROR_METRICS,
    REQUEST_QUERY,
    SPAN_LATENCY,
)
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import READ_ONLY_METHODS, cell_silo_endpoint
from sentry.api.bases.organization import OrganizationPermission
from sentry.api.bases.project import ProjectEndpoint, ProjectPermission
from sentry.apidocs import constants
from sentry.apidocs.parameters import GlobalParams
from sentry.models.project import Project
from sentry.notebooks.endpoints.validators.base import StrictCamelSnakeValidator
from sentry.seer.anomaly_context.context import assemble_context
from sentry.seer.anomaly_context.context_queries import (
    FAILURE_COUNT,
    ContextQueries,
    failed_spans,
)
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.seer.anomaly_context.investigation_scope import InvestigationScope

_AGGREGATES_BY_DATASET = {
    "errors": {AGGREGATES[metric] for metric in ERROR_METRICS},
    "spans": {AGGREGATES[metric] for metric in (*SPAN_LATENCY, Metric.FAILURE_RATE)},
}
_COUNTS = {aggregate for metric, aggregate in AGGREGATES.items() if metric.is_count}
_FIELD = r"^[\w.:-]+$"
_EARLIEST_START = datetime.min.replace(tzinfo=UTC) + timedelta(days=1)


class AnomalyQueryValidator(StrictCamelSnakeValidator):
    dataset = serializers.ChoiceField(choices=["errors", "events", "spans", "transactions"])
    aggregate = serializers.ChoiceField(choices=[*AGGREGATES.values(), FAILURE_COUNT])
    query = serializers.CharField(allow_blank=True, max_length=4096)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs["dataset"] == "events":
            attrs["dataset"] = "errors"
        elif attrs["dataset"] == "transactions":
            attrs["dataset"] = "spans"
            query = attrs["query"]
            attrs["query"] = f"{REQUEST_QUERY} AND ({query})" if query else REQUEST_QUERY
        if attrs["dataset"] == "spans" and attrs["aggregate"] == FAILURE_COUNT:
            attrs["aggregate"] = AGGREGATES[Metric.COUNT]
            attrs["query"] = failed_spans(attrs["query"])
        if attrs["aggregate"] not in _AGGREGATES_BY_DATASET[attrs["dataset"]]:
            raise serializers.ValidationError("Unsupported aggregate for this dataset.")
        return attrs


class AnomalySeriesValidator(AnomalyQueryValidator):
    group_by = serializers.RegexField(_FIELD, max_length=200, required=False)
    dimension_value = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False, max_length=1024
    )
    per = AnomalyQueryValidator(required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        if ("group_by" in attrs) != ("dimension_value" in attrs):
            raise serializers.ValidationError("Pass group_by and dimension_value together.")
        if attrs["dataset"] == "errors" and "group_by" in attrs:
            if attrs["group_by"] not in ("issue.id", "release"):
                raise serializers.ValidationError("Group errors by issue.id or release.")
            if attrs["group_by"] == "issue.id" and not attrs["dimension_value"].isdecimal():
                raise serializers.ValidationError("Expected a numeric issue ID.")
        per = attrs.get("per")
        if per and (attrs["aggregate"] not in _COUNTS or per["aggregate"] not in _COUNTS):
            raise serializers.ValidationError("A rate needs two counts.")
        return attrs


class AnomalyContextValidator(StrictCamelSnakeValidator):
    started_at = serializers.DateTimeField(default_timezone=UTC)
    ended_at = serializers.DateTimeField(default_timezone=UTC, required=False)
    environment = serializers.CharField(allow_blank=True, trim_whitespace=False, max_length=200)
    series = AnomalySeriesValidator(many=True, min_length=1, max_length=4)
    breakdowns = serializers.ListField(
        child=serializers.RegexField(_FIELD, max_length=200), max_length=3, default=list
    )


class AnomalyContextPermission(ProjectPermission):
    # POST carries nested series and filters. All operations are reads.
    scope_map = {"POST": OrganizationPermission.scope_map["GET"]}


@extend_schema(tags=["Investigations"])
@cell_silo_endpoint
class ProjectAnomalyContextEndpoint(ProjectEndpoint):
    owner = ApiOwner.ML_AI
    publish_status = {"POST": ApiPublishStatus.PRIVATE}
    permission_classes = (AnomalyContextPermission,)
    read_only_methods = READ_ONLY_METHODS | {"POST"}

    @extend_schema(
        operation_id="Compare Project Anomaly Series",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, GlobalParams.PROJECT_ID_OR_SLUG],
        request=AnomalyContextValidator,
        responses={
            200: OpenApiTypes.OBJECT,
            400: constants.RESPONSE_BAD_REQUEST,
            403: constants.RESPONSE_FORBIDDEN,
            404: constants.RESPONSE_NOT_FOUND,
        },
    )
    def post(self, request: Request, project: Project) -> Response:
        """Compare up to four series and break down the first.

        An empty environment selects untagged events. Each result reports its own availability.
        """
        organization = project.organization
        if not features.has("organizations:investigations", organization, actor=request.user):
            return Response({"detail": "Investigations are unavailable."}, status=404)
        validator = AnomalyContextValidator(data=request.data)
        if not validator.is_valid():
            return Response({"detail": validator.errors}, status=400)
        data = validator.validated_data
        now = datetime.now(UTC)
        start, end = data["started_at"], data.get("ended_at")
        if not _EARLIEST_START <= start <= now or (end is not None and not start < end <= now):
            return Response(
                {"detail": "Expected a past start and a later end up to now."}, status=400
            )
        windows = IncidentWindows.from_start(start, ended_at=end, now=now)
        if not windows.can_measure(organization):
            return Response(
                {"detail": "The incident and its preceding 24 hours exceed the available history."},
                status=400,
            )

        scope = InvestigationScope(
            project=project,
            environment=data["environment"],
            access=request.access,
            windows=windows,
        )
        queries = ContextQueries.for_series(data["series"], data["breakdowns"])
        return Response(assemble_context(scope, queries))
