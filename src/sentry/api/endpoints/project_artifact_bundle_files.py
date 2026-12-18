from __future__ import annotations

from datetime import datetime
from typing import Any, cast

from django.core.exceptions import ValidationError
from django.utils.functional import cached_property
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectArtifactPermission, ProjectEndpoint
from sentry.api.endpoints.artifact_bundles import ArtifactBundleErrorResponse
from sentry.api.paginator import ChainPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.artifactbundle import (
    ArtifactBundleFilesResponse,
    ArtifactBundleFilesSerializer,
)
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.artifact_bundle_examples import ArtifactBundleExamples
from sentry.apidocs.parameters import ArtifactBundleParams, CursorQueryParam, GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import MAX_ARTIFACT_BUNDLE_FILES_OFFSET
from sentry.models.artifactbundle import ArtifactBundle, ArtifactBundleArchive
from sentry.models.project import Project
from sentry.ratelimits.config import SENTRY_RATELIMITER_GROUP_DEFAULTS, RateLimitConfig


class ArtifactFile:
    def __init__(self, file_path: str, info: dict[str, Any]) -> None:
        self.file_path = file_path
        self.info = info

    def __eq__(self, other: object) -> bool:
        return self.file_path == cast(ArtifactFile, other).file_path

    def __hash__(self) -> int:
        return hash(self.file_path)

    def __lt__(self, other: ArtifactFile) -> bool:
        return self.file_path < other.file_path


class ArtifactBundleSource:
    def __init__(self, files: dict[str, dict[str, Any]]) -> None:
        self._files = files

    @cached_property
    def sorted_and_filtered_files(self) -> list[ArtifactFile]:
        return sorted(
            [
                ArtifactFile(file_path=file_path, info=info)
                for file_path, info in self._files.items()
            ]
        )

    def __len__(self) -> int:
        return len(self.sorted_and_filtered_files)

    def __getitem__(self, range: slice | int) -> list[ArtifactFile] | ArtifactFile:
        return self.sorted_and_filtered_files[range]


@extend_schema(tags=["Releases"])
@cell_silo_endpoint
class ProjectArtifactBundleFilesEndpoint(ProjectEndpoint):
    owner = ApiOwner.OWNERS_INGEST
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    permission_classes = (ProjectArtifactPermission,)
    rate_limits = RateLimitConfig(
        group="CLI", limit_overrides={"GET": SENTRY_RATELIMITER_GROUP_DEFAULTS["default"]}
    )

    @extend_schema(
        operation_id="listProjectArtifactBundleFiles",
        summary="List an Artifact Bundle's Files",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ArtifactBundleParams.BUNDLE_ID,
            OpenApiParameter(
                name="query",
                location="query",
                required=False,
                type=str,
                description="If set, only return files whose URL or debug ID contains this text, ignoring case.",
            ),
            OpenApiParameter(
                name="per_page",
                location="query",
                required=False,
                type=int,
                description="The number of files to return per page, up to 100. By default, this is 100.",
            ),
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ArtifactBundleFilesResponse", ArtifactBundleFilesResponse
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ArtifactBundleExamples.LIST_ARTIFACT_BUNDLE_FILES,
    )
    def get(
        self, request: Request, project: Project, bundle_id: str
    ) -> Response[ArtifactBundleFilesResponse] | Response[ArtifactBundleErrorResponse]:
        """
        Return an artifact bundle of a project, with its release associations and a page of
        the files in it. Returns 400 if the bundle doesn't exist or doesn't belong to the
        project.
        """
        query = request.GET.get("query")

        try:
            artifact_bundle = ArtifactBundle.objects.filter(
                organization_id=project.organization.id,
                bundle_id=bundle_id,
                projectartifactbundle__project_id=project.id,
            )[0]
        except (IndexError, ValidationError):
            return Response(
                {
                    "error": f"The artifact bundle with {bundle_id} is not bound to this project or doesn't exist"
                },
                status=400,
            )

        try:
            # We open the archive to fetch the number of files.
            archive = ArtifactBundleArchive(artifact_bundle.get_file(), build_memory_map=False)
        except Exception:
            return Response(
                {"error": f"The archive of artifact bundle {bundle_id} can't be opened"}
            )

        def serialize_results(r: ArtifactBundleSource) -> object:
            # Here we don't query with project_id under the assumption that the above's code checks for it. In case
            # the get_release_associations method is going to be used in other places, a project_id check should
            # still be performed to avoid any security problems.
            associations = ArtifactBundle.get_release_associations(
                project.organization.id, artifact_bundle
            )

            def format_date(date: datetime | None) -> str | None:
                return None if date is None else date.isoformat()[:19] + "Z"

            return serialize(
                {
                    "bundleId": str(artifact_bundle.bundle_id),
                    "date": format_date(artifact_bundle.date_uploaded),
                    "dateModified": format_date(artifact_bundle.date_last_modified),
                    "fileCount": artifact_bundle.artifact_count,
                    "associations": associations,
                    "files": serialize(
                        # We need to convert the dictionary to a list in order to properly use the serializer.
                        r,
                        request.user,
                        ArtifactBundleFilesSerializer(archive),
                    ),
                },
                request.user,
            )

        try:
            return self.paginate(
                request=request,
                sources=[ArtifactBundleSource(archive.get_files_by_url_or_debug_id(query))],
                paginator_cls=ChainPaginator,
                max_offset=MAX_ARTIFACT_BUNDLE_FILES_OFFSET,
                on_results=serialize_results,
            )
        finally:
            # We must close the archive before returning the value, otherwise we will get an error.
            archive.close()
