from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Annotated, TypedDict, assert_never

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import analytics
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.response_types import (
    DetailResponse,
    ValidationErrorResponse,
    as_validation_errors,
)
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.auth.staff import is_active_staff
from sentry.models.organization import Organization
from sentry.preprod.analytics import PreprodStatusCheckApprovalCreatedEvent
from sentry.preprod.approvals import can_approve, get_approval_result, has_matching_approval
from sentry.preprod.models import PreprodArtifact, PreprodComparisonApproval
from sentry.preprod.vcs.status_checks.size.tasks import create_preprod_status_check_task
from sentry.preprod.vcs.tasks import update_preprod_snapshot_vcs
from sentry.ratelimits.config import RateLimitConfig
from sentry.types.ratelimit import RateLimit, RateLimitCategory

logger = logging.getLogger(__name__)

FEATURE_TYPE_MAP = {
    "snapshots": PreprodComparisonApproval.FeatureType.SNAPSHOTS,
    "size": PreprodComparisonApproval.FeatureType.SIZE,
}


def _sync_vcs(
    feature_type: PreprodComparisonApproval.FeatureType, artifact: PreprodArtifact
) -> None:
    if feature_type == PreprodComparisonApproval.FeatureType.SNAPSHOTS:
        update_preprod_snapshot_vcs(preprod_artifact_id=artifact.id, caller="approval_endpoint")
    elif feature_type == PreprodComparisonApproval.FeatureType.SIZE:
        create_preprod_status_check_task(
            preprod_artifact_id=artifact.id, caller="approval_endpoint"
        )
    else:
        assert_never(feature_type)


class PreprodArtifactApprovePermission(OrganizationPermission):
    scope_map = {
        "POST": ["project:write", "project:admin", "project:releases"],
    }


class PreprodArtifactApproveResponse(TypedDict):
    detail: Annotated[
        str, ApiDescription("`Approved` when the approval is created, or `Already approved`")
    ]


class PreprodArtifactApproveSerializer(serializers.Serializer[dict[str, str]]):
    feature_type = serializers.ChoiceField(
        choices=list(FEATURE_TYPE_MAP),
        help_text="The check to approve: `size` for Size Analysis or `snapshots` for Snapshots.",
    )


@extend_schema(tags=["Mobile Builds"])
@extend_schema_view(
    post=extend_schema(
        operation_id="approveOrganizationPreprodArtifact",
        summary="Approve a build's Size Analysis or Snapshot check",
        description=(
            "Approve the Size Analysis or Snapshot check of a build and update its status check. "
            "Returns 201 when the approval is created, 200 when the check is already approved, "
            "and 400 when the check doesn't need approval."
        ),
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OpenApiParameter(
                name="artifact_id",
                description="The ID of the build artifact.",
                required=True,
                type=str,
                location="path",
            ),
        ],
        request=PreprodArtifactApproveSerializer,
        responses={
            200: inline_sentry_response_serializer(
                "PreprodArtifactAlreadyApproved", PreprodArtifactApproveResponse
            ),
            201: inline_sentry_response_serializer(
                "PreprodArtifactApproved", PreprodArtifactApproveResponse
            ),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
)
@cell_silo_endpoint
class OrganizationPreprodArtifactApproveEndpoint(OrganizationEndpoint):
    owner = ApiOwner.EMERGE_TOOLS
    publish_status = {
        "POST": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset()
    permission_classes = (PreprodArtifactApprovePermission,)
    rate_limits = RateLimitConfig(
        limit_overrides={
            "POST": {
                RateLimitCategory.ORGANIZATION: RateLimit(limit=100, window=60),
            }
        }
    )

    def post(
        self, request: Request, organization: Organization, artifact_id: str
    ) -> (
        Response[PreprodArtifactApproveResponse]
        | Response[DetailResponse]
        | Response[ValidationErrorResponse]
    ):
        serializer = PreprodArtifactApproveSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)

        feature_type_str = serializer.validated_data["feature_type"]
        feature_type = FEATURE_TYPE_MAP[feature_type_str]

        try:
            artifact = PreprodArtifact.objects.get(
                id=artifact_id,
                project__organization_id=organization.id,
            )
        except (PreprodArtifact.DoesNotExist, ValueError):
            return Response({"detail": "Artifact not found"}, status=404)

        if not request.access.has_project_access(artifact.project) and not is_active_staff(request):
            return Response({"detail": "Artifact not found"}, status=404)

        # No unique constraint on this model, so check then create (see snapshots/tasks.py)
        if has_matching_approval(artifact, feature_type):
            _sync_vcs(feature_type, artifact)
            return Response({"detail": "Already approved"}, status=200)

        if not can_approve(artifact, feature_type):
            return Response({"detail": "This build doesn't need approval"}, status=400)

        PreprodComparisonApproval.objects.create(
            preprod_artifact=artifact,
            preprod_feature_type=feature_type,
            approved_by_id=acting_user_id(request.user),
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
            approved_at=datetime.now(timezone.utc),
            extras={"result": get_approval_result(artifact, feature_type)},
        )

        analytics.record(
            PreprodStatusCheckApprovalCreatedEvent(
                organization_id=organization.id,
                project_id=artifact.project_id,
                artifact_id=artifact.id,
                product=feature_type_str,
                source="web" if request.auth is None else "api",
            )
        )

        PreprodComparisonApproval.objects.filter(
            preprod_artifact=artifact,
            preprod_feature_type=feature_type,
            approval_status=PreprodComparisonApproval.ApprovalStatus.NEEDS_APPROVAL,
        ).delete()

        _sync_vcs(feature_type, artifact)

        return Response({"detail": "Approved"}, status=201)
