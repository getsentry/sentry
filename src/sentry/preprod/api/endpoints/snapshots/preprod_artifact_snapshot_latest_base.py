from __future__ import annotations

import logging
from typing import Any, cast

import meteorjson as orjson
from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import analytics
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import (
    OrganizationArtifactPermission,
    OrganizationEndpoint,
)
from sentry.api.helpers.projects import PROJECT_ID_OR_SLUG_SCHEMA
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND
from sentry.apidocs.examples.preprod_examples import PreprodExamples
from sentry.apidocs.formats import iso_datetime
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.auth.staff import is_active_staff
from sentry.constants import ObjectStatus
from sentry.issues.action_log.request import resolve_action_source
from sentry.models.organization import Organization
from sentry.preprod.analytics import PreprodArtifactApiGetLatestBaseSnapshotEvent
from sentry.preprod.api.endpoints.snapshots.preprod_artifact_snapshot import (
    _strip_to_compact,
)
from sentry.preprod.api.models.public.snapshots import (
    LatestBaseSnapshotImageResponseDict,
    LatestBaseSnapshotResponseDict,
)
from sentry.preprod.models import PreprodArtifact
from sentry.preprod.snapshots.image_serialization import build_head_image_dict
from sentry.preprod.snapshots.storage import get_snapshot_storage

logger = logging.getLogger(__name__)

LATEST_BASE_SNAPSHOT_GET_QUERY_PARAMS: dict[str, Any] = {
    "app_id": {"type": "string", "required": True, "description": "App identifier to match"},
    "branch": {
        "type": "string",
        "required": False,
        "description": "Git branch name (filters on commit_comparison.head_ref)",
    },
    "compact_metadata": {
        "type": "string",
        "required": False,
        "default": "0",
        "description": "Set to '1' or 'true' to strip image metadata to display_name, image_file_name, group, description",
    },
    "project": {
        "type": "integer|string",
        "required": False,
        "description": "Project ID or slug to scope the lookup when app_id is not unique across projects or project inference is unavailable.",
    },
    "projectSlug": {
        "type": "string",
        "required": False,
        "description": "Project slug to scope the lookup. Use either projectSlug or project when app_id is not unique across projects or project inference is unavailable.",
    },
}


@extend_schema(tags=["Snapshots"])
@cell_silo_endpoint
class OrganizationPreprodLatestBaseSnapshotEndpoint(OrganizationEndpoint):
    owner = ApiOwner.EMERGE_TOOLS
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }
    permission_classes = (OrganizationArtifactPermission,)

    @extend_schema(
        operation_id="getOrganizationPreprodArtifactSnapshotLatestBase",
        summary="Retrieve latest base Snapshot",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OpenApiParameter(
                name="app_id",
                type=str,
                location="query",
                required=True,
                description="App identifier to match.",
            ),
            OpenApiParameter(
                name="branch",
                type=str,
                location="query",
                required=False,
                description="Git branch name to filter on.",
            ),
            OpenApiParameter(
                name="project",
                type=PROJECT_ID_OR_SLUG_SCHEMA,
                location="query",
                required=False,
                description="Project ID or slug to scope the lookup.",
            ),
            OpenApiParameter(
                name="compact_metadata",
                type=str,
                location="query",
                required=False,
                description="Set to '1' or 'true' to strip image metadata to display_name, image_file_name, group, description, and image_url only.",
            ),
        ],
        request=None,
        responses={
            200: inline_sentry_response_serializer(
                "LatestBaseSnapshotResponse", LatestBaseSnapshotResponseDict
            ),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=PreprodExamples.GET_LATEST_BASE_SNAPSHOT,
    )
    def get(
        self,
        request: Request,
        organization: Organization,
    ) -> Response[LatestBaseSnapshotResponseDict] | Response[DetailResponse]:
        """
        Retrieve the most recent base snapshot for a given app.

        A base snapshot is one uploaded without a `base_sha` (i.e., a snapshot
        from a base branch like `main`). Use the optional `branch` and `project`
        parameters to narrow the search.

        The response includes the full image list with download URLs. Use
        `compact_metadata=1` to reduce image metadata.

        This endpoint requires a bearer token with `project:read` access.
        """
        for param, spec in LATEST_BASE_SNAPSHOT_GET_QUERY_PARAMS.items():
            if spec.get("required") and not request.GET.get(param):
                return Response({"detail": f"{param} query parameter is required"}, status=400)

        app_id = request.GET.get("app_id")

        branch = request.GET.get("branch")
        compact = request.GET.get("compact_metadata", "0") in ("1", "true")

        project_filter = self.get_single_project_id_or_slug_from_request(
            request, error_detail="Invalid project parameter"
        )

        qs = (
            PreprodArtifact.objects.filter(
                project__organization_id=organization.id,
                project__status=ObjectStatus.ACTIVE,
                app_id=app_id,
                preprodsnapshotmetrics__isnull=False,
            )
            .filter(
                Q(commit_comparison__isnull=True)
                | Q(commit_comparison__base_sha__isnull=True)
                | Q(commit_comparison__base_sha="")
            )
            .select_related("commit_comparison", "project", "preprodsnapshotmetrics")
        )

        if not is_active_staff(request) and not request.access.has_global_access:
            qs = qs.filter(project_id__in=request.access.accessible_project_ids)

        if project_filter is not None:
            if project_filter.project_id is not None:
                qs = qs.filter(project_id=project_filter.project_id)
            if project_filter.project_slug is not None:
                qs = qs.filter(project__slug=project_filter.project_slug)
        if branch:
            qs = qs.filter(commit_comparison__head_ref=branch)

        artifact = qs.order_by("-date_added").first()

        if artifact is None:
            return Response({"detail": "No snapshot found"}, status=404)

        analytics.record(
            PreprodArtifactApiGetLatestBaseSnapshotEvent(
                organization_id=organization.id,
                project_id=artifact.project_id,
                user_id=acting_user_id(request.user),
                artifact_id=str(artifact.id),
                app_id=app_id,
                client=resolve_action_source(request),
            )
        )

        snapshot_metrics = artifact.preprodsnapshotmetrics
        manifest_key = (snapshot_metrics.extras or {}).get("manifest_key")
        if not manifest_key:
            return Response({"detail": "Manifest key not found"}, status=404)

        try:
            session = get_snapshot_storage(artifact.project)
            response = session.get(manifest_key)
            if response is None:
                logger.info(
                    "preprod.snapshot.manifest_missing",
                    extra={"preprod_artifact_id": artifact.id, "manifest_key": manifest_key},
                )
                return Response({"detail": "No snapshot found"}, status=404)
            manifest_data = orjson.loads(response.payload.read())
            manifest_images = manifest_data.get("images", {})
            manifest_diff_threshold = manifest_data.get("diff_threshold")
        except Exception:
            logger.exception(
                "Failed to retrieve snapshot manifest",
                extra={
                    "preprod_artifact_id": artifact.id,
                    "manifest_key": manifest_key,
                },
            )
            return Response({"detail": "Internal server error"}, status=500)

        image_base_url = f"/api/0/projects/{organization.slug}/{artifact.project.slug}/files/images"

        images: list[LatestBaseSnapshotImageResponseDict] = []
        for key, metadata in sorted(manifest_images.items()):
            img = cast(
                LatestBaseSnapshotImageResponseDict,
                build_head_image_dict(key, metadata, manifest_diff_threshold),
            )
            img["image_url"] = f"{image_base_url}/{metadata['content_hash']}/"
            images.append(img)

        response_data: LatestBaseSnapshotResponseDict = {
            "head_artifact_id": str(artifact.id),
            "project_id": str(artifact.project_id),
            "project_slug": artifact.project.slug,
            "app_id": artifact.app_id,
            "image_count": snapshot_metrics.image_count,
            "images": images,
            "diff_threshold": manifest_diff_threshold,
            "date_added": iso_datetime(artifact.date_added),
        }

        cc = artifact.commit_comparison
        if cc:
            response_data["vcs_info"] = {
                "head_sha": cc.head_sha,
                "base_sha": cc.base_sha,
                "head_ref": cc.head_ref,
                "base_ref": cc.base_ref,
                "head_repo_name": cc.head_repo_name,
                "pr_number": cc.pr_number,
            }

        if compact:
            compact_data = cast(dict[str, Any], response_data)
            compact_data["images"] = [
                {**_strip_to_compact(img), "image_url": img["image_url"]}
                for img in compact_data["images"]
            ]

        return Response(response_data)
