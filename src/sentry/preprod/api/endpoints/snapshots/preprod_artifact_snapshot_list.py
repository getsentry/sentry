from __future__ import annotations

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import (
    OrganizationArtifactPermission,
    OrganizationEndpoint,
)
from sentry.api.helpers.projects import PROJECT_ID_OR_SLUG_SCHEMA
from sentry.api.paginator import OffsetPaginator
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_FORBIDDEN
from sentry.apidocs.examples.preprod_examples import PreprodExamples
from sentry.apidocs.formats import iso_datetime
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.staff import is_active_staff
from sentry.constants import ObjectStatus
from sentry.models.organization import Organization
from sentry.preprod.api.models.public.snapshots import (
    SnapshotListItemResponseDict,
    VcsInfoResponseDict,
)
from sentry.preprod.models import PreprodArtifact
from sentry.preprod.retention import unexpired_artifacts


class SnapshotListQuerySerializer(serializers.Serializer[dict[str, str]]):
    app_id = serializers.CharField(
        required=False, allow_blank=True, help_text="App identifier to match."
    )
    branch = serializers.CharField(
        required=False, allow_blank=True, help_text="Git branch name to filter on."
    )


def _serialize_snapshot(artifact: PreprodArtifact) -> SnapshotListItemResponseDict:
    snapshot_metrics = artifact.preprodsnapshotmetrics
    vcs_info: VcsInfoResponseDict = {}
    cc = artifact.commit_comparison
    if cc:
        vcs_info = {
            "head_sha": cc.head_sha,
            "base_sha": cc.base_sha,
            "provider": cc.provider,
            "head_repo_name": cc.head_repo_name,
            "base_repo_name": cc.base_repo_name,
            "head_ref": cc.head_ref,
            "base_ref": cc.base_ref,
            "pr_number": cc.pr_number,
        }
    return {
        "head_artifact_id": str(artifact.id),
        "project_id": str(artifact.project_id),
        "project_slug": artifact.project.slug,
        "app_id": artifact.app_id,
        "state": PreprodArtifact.ArtifactState(artifact.state).name,
        "image_count": snapshot_metrics.image_count,
        "is_selective": snapshot_metrics.is_selective,
        "date_added": iso_datetime(artifact.date_added),
        "vcs_info": vcs_info,
    }


@extend_schema(tags=["Snapshots"])
@cell_silo_endpoint
class OrganizationPreprodSnapshotListEndpoint(OrganizationEndpoint):
    owner = ApiOwner.EMERGE_TOOLS
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    permission_classes = (OrganizationArtifactPermission,)

    @extend_schema(
        operation_id="listOrganizationPreprodArtifactSnapshots",
        summary="List Snapshots",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OpenApiParameter(
                name="project",
                type=PROJECT_ID_OR_SLUG_SCHEMA,
                location="query",
                required=False,
                description="Project ID or slug to list snapshots for.",
            ),
            SnapshotListQuerySerializer,
            CursorQueryParam,
            OpenApiParameter(
                name="per_page",
                type=int,
                location="query",
                required=False,
                description="Maximum results per page, up to 100. Defaults to 25.",
            ),
        ],
        request=None,
        responses={
            200: inline_sentry_response_serializer(
                "ListSnapshotsResponse", list[SnapshotListItemResponseDict]
            ),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
        },
        examples=PreprodExamples.LIST_SNAPSHOTS,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[list[SnapshotListItemResponseDict]]:
        """
        List the snapshots of an organization, newest first.

        Each item is the build that a snapshot was uploaded with. Pass its
        `head_artifact_id` to the snapshot endpoints to read its images and
        comparison. Use `project`, `app_id`, and `branch` to narrow the list.

        This endpoint requires a bearer token with `project:read` access.
        """
        project_filter = self.get_single_project_id_or_slug_from_request(
            request, error_detail="Invalid project parameter"
        )

        queryset = PreprodArtifact.objects.filter(
            unexpired_artifacts(),
            project__organization_id=organization.id,
            project__status=ObjectStatus.ACTIVE,
            preprodsnapshotmetrics__isnull=False,
        ).select_related("commit_comparison", "project", "preprodsnapshotmetrics")

        if not is_active_staff(request) and not request.access.has_global_access:
            queryset = queryset.filter(project_id__in=request.access.accessible_project_ids)

        if project_filter is not None:
            if project_filter.project_id is not None:
                queryset = queryset.filter(project_id=project_filter.project_id)
            if project_filter.project_slug is not None:
                queryset = queryset.filter(project__slug=project_filter.project_slug)

        query = SnapshotListQuerySerializer(data=request.GET)
        query.is_valid(raise_exception=True)

        app_id = query.validated_data.get("app_id")
        if app_id:
            queryset = queryset.filter(app_id=app_id)

        branch = query.validated_data.get("branch")
        if branch:
            queryset = queryset.filter(commit_comparison__head_ref=branch)

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by=("-date_added", "-id"),
            on_results=lambda artifacts: [_serialize_snapshot(a) for a in artifacts],
            paginator_cls=OffsetPaginator,
            default_per_page=25,
            max_per_page=100,
        )
