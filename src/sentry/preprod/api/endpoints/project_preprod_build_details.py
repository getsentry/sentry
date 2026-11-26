from __future__ import annotations

import logging

from rest_framework.request import Request
from rest_framework.response import Response

from sentry import analytics
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.auth.principal import acting_user_id
from sentry.models.project import Project
from sentry.preprod.analytics import PreprodArtifactApiGetBuildDetailsEvent
from sentry.preprod.api.bases.preprod_artifact_endpoint import PreprodArtifactEndpoint
from sentry.preprod.api.models.project_preprod_build_details_models import (
    SizeInfoCompleted,
    SizeInfoNotRan,
    transform_preprod_artifact_to_build_details,
)
from sentry.preprod.approvals import can_approve
from sentry.preprod.models import PreprodArtifact, PreprodComparisonApproval
from sentry.preprod.retention import is_size_analysis_expired

logger = logging.getLogger(__name__)


@cell_silo_endpoint
class ProjectPreprodBuildDetailsEndpoint(PreprodArtifactEndpoint):
    owner = ApiOwner.EMERGE_TOOLS
    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
    }

    def get(
        self,
        request: Request,
        project: Project,
        head_artifact_id: int,
        head_artifact: PreprodArtifact,
    ) -> Response:
        """
        Get the build details for a preprod artifact
        ````````````````````````````````````````````````````

        Get the build details for a preprod artifact.

        :pparam string organization_id_or_slug: the id or slug of the organization the
                                          artifact belongs to.
        :pparam string project_id_or_slug: the id or slug of the project to retrieve the
                                     artifact from.
        :pparam string head_artifact_id: the ID of the preprod artifact to get build details for.
        :auth: required
        """

        analytics.record(
            PreprodArtifactApiGetBuildDetailsEvent(
                organization_id=project.organization_id,
                project_id=project.id,
                user_id=acting_user_id(request.user),
                artifact_id=str(head_artifact_id),
            )
        )

        if head_artifact.state == PreprodArtifact.ArtifactState.FAILED:
            return Response({"error": head_artifact.error_message}, status=400)
        else:
            # The build outlives its size analysis where Build Distribution has the
            # longer retention. It is then returned without the size analysis.
            build_details = transform_preprod_artifact_to_build_details(
                head_artifact,
                size_analysis_expired=is_size_analysis_expired(head_artifact, project.organization),
            )
            size_info = build_details.size_info
            if (
                isinstance(size_info, (SizeInfoCompleted, SizeInfoNotRan))
                and size_info.approval_status is None
                and can_approve(head_artifact, PreprodComparisonApproval.FeatureType.SIZE)
            ):
                size_info.approval_status = "requires_approval"
            return Response(build_details.dict())
