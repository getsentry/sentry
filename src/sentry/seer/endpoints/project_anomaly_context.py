"""Read anomaly context for follow-up comparisons in a Seer investigation."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.anomaly_detection.contracts import Metric
from sentry.anomaly_detection.inputs.measurements import (
    AGGREGATES,
    ERROR_METRICS,
    SPAN_COUNTS,
)
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import READ_ONLY_METHODS, cell_silo_endpoint
from sentry.api.bases.organization import OrganizationPermission
from sentry.api.bases.project import ProjectEndpoint, ProjectPermission
from sentry.apidocs import constants
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.project import Project
from sentry.seer.anomaly_context.context import AnomalyContext, assemble_context
from sentry.seer.anomaly_context.context_queries import (
    COUNTS,
    SPAN_DURATION_PERCENTILES,
    ContextQueries,
)
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.seer.anomaly_context.investigation_scope import InvestigationScope

_AGGREGATES_BY_DATASET = {
    "errors": {AGGREGATES[metric] for metric in ERROR_METRICS},
    "spans": {AGGREGATES[metric] for metric in (*SPAN_COUNTS, Metric.FAILURE_RATE)}
    | SPAN_DURATION_PERCENTILES,
}
_FIELD = r"^[\w.:-]+$"


class SnakeCaseValidator(serializers.Serializer[None]):
    """Agents copy series between the context and the request, so both use the same keys."""

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        if isinstance(data, dict) and (unknown := sorted(set(data) - set(self.fields))):
            raise serializers.ValidationError({field: "Unknown field." for field in unknown})
        return super().to_internal_value(data)


class AnomalyQueryValidator(SnakeCaseValidator):
    """What to measure, and over which events."""

    dataset = serializers.ChoiceField(
        choices=list(_AGGREGATES_BY_DATASET),
        help_text="For requests (transactions), use spans with the query is_transaction:true.",
    )
    aggregate = serializers.ChoiceField(
        choices=sorted(set().union(*_AGGREGATES_BY_DATASET.values())),
        help_text=" ".join(
            f"For {dataset}: {', '.join(sorted(aggregates))}."
            for dataset, aggregates in _AGGREGATES_BY_DATASET.items()
        ),
    )
    query = serializers.CharField(
        allow_blank=True,
        max_length=4096,
        help_text="A search that selects individual events. It can't filter on aggregates, "
        "like count():>100. Empty selects every event.",
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs["aggregate"] not in _AGGREGATES_BY_DATASET[attrs["dataset"]]:
            raise serializers.ValidationError("Unsupported aggregate for this dataset.")
        return attrs


class AnomalySeriesValidator(AnomalyQueryValidator):
    """A series of per-minute measurements."""

    group_by = serializers.RegexField(
        _FIELD,
        max_length=200,
        required=False,
        help_text="Measure one value of this field, named by dimension_value.",
    )
    dimension_value = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=False,
        max_length=1024,
        help_text="The group_by field's exact value. Empty selects events without the field.",
    )
    per = AnomalyQueryValidator(
        required=False,
        help_text="Divide by this series to get a rate, such as errors per request. "
        "Both need to be counts.",
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        if ("group_by" in attrs) != ("dimension_value" in attrs):
            raise serializers.ValidationError("Pass group_by and dimension_value together.")
        per = attrs.get("per")
        if per and (attrs["aggregate"] not in COUNTS or per["aggregate"] not in COUNTS):
            raise serializers.ValidationError("A rate needs two counts.")
        return attrs


class AnomalyContextValidator(SnakeCaseValidator):
    """The incident to measure, and the series to compare."""

    started_at = serializers.DateTimeField(
        default_timezone=UTC, help_text="When the incident started."
    )
    ended_at = serializers.DateTimeField(
        default_timezone=UTC,
        required=False,
        help_text="When the incident ended. Leave it out to compare through now.",
    )
    environment = serializers.CharField(
        allow_blank=True,
        trim_whitespace=False,
        max_length=200,
        help_text="The environment's exact name. Empty selects only events without an "
        "environment, not every environment.",
    )
    firing = AnomalySeriesValidator(help_text="The series that fired. Breakdowns split this one.")
    compare_with = serializers.ListField(
        child=AnomalySeriesValidator(),
        max_length=3,
        default=list,
        help_text="Up to three other series to measure over the same periods.",
    )
    breakdowns = serializers.ListField(
        child=serializers.RegexField(_FIELD, max_length=200),
        max_length=3,
        default=list,
        help_text="Up to three fields to split the firing series by, showing the top values of "
        "each. Its group_by field is always included.",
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
            200: inline_sentry_response_serializer("AnomalyContextResponse", AnomalyContext),
            400: constants.RESPONSE_BAD_REQUEST,
            403: constants.RESPONSE_FORBIDDEN,
            404: constants.RESPONSE_NOT_FOUND,
        },
    )
    def post(self, request: Request, project: Project) -> Response:
        """
        Compare an anomaly's series with the hour and the 24 hours before the incident, and list
        what changed around its start. Check each part's `ok` before using it.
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
        if start > now or (end is not None and not start < end <= now):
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
        queries = ContextQueries.for_series(
            data["firing"], data["compare_with"], data["breakdowns"]
        )
        return Response(assemble_context(scope, queries))
