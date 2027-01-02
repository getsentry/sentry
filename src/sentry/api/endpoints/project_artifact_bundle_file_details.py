import base64
import binascii
import posixpath

import sentry_sdk
from django.core.exceptions import ValidationError
from django.http.response import FileResponse, HttpResponseBase
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectArtifactPermission, ProjectEndpoint
from sentry.api.endpoints.debug_files import has_download_permission
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.parameters import ArtifactBundleParams, GlobalParams
from sentry.models.artifactbundle import ArtifactBundle, ArtifactBundleArchive
from sentry.models.project import Project
from sentry.releases.endpoints.project_release_file_details import ClosesDependentFiles


class ProjectArtifactBundleFileDetailsMixin:
    @classmethod
    def download_file_from_artifact_bundle(
        cls, file_path: str, archive: ArtifactBundleArchive
    ) -> Response | FileResponse:
        try:
            fp, headers = archive.get_file(file_path)
            file_info = archive.get_file_info(file_path)
        except Exception:
            # In case we fail here, we want to close the fail before returning.
            archive.close()
            return Response(
                {"error": f"The file {file_path} can't be found in the artifact bundle"},
                status=404,
            )

        response = FileResponse(
            ClosesDependentFiles(fp, archive),
            content_type=headers.get("content-type", "application/octet-stream"),
        )
        if file_info is not None:
            response["Content-Length"] = file_info.file_size
        response["Content-Disposition"] = 'attachment; filename="%s"' % posixpath.basename(
            " ".join(file_path.split())
        )

        return response


@extend_schema(tags=["Releases"])
@cell_silo_endpoint
class ProjectArtifactBundleFileDetailsEndpoint(
    ProjectEndpoint, ProjectArtifactBundleFileDetailsMixin
):
    owner = ApiOwner.OWNERS_INGEST
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    permission_classes = (ProjectArtifactPermission,)

    @extend_schema(
        operation_id="getProjectArtifactBundleFile",
        summary="Retrieve an Artifact Bundle's File",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ArtifactBundleParams.BUNDLE_ID,
            ArtifactBundleParams.FILE_ID,
        ],
        responses={
            (200, "application/octet-stream"): OpenApiResponse(
                response=OpenApiTypes.BINARY,
                description="The file contents, as an attachment. The `Content-Type` header is the one stored with the file, or `application/octet-stream`.",
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def get(
        self, request: Request, project: Project, bundle_id: str, file_id: str
    ) -> HttpResponseBase:
        """
        Download a file from an artifact bundle of a project. Returns 400 if the bundle
        doesn't exist or doesn't belong to the project, 403 if the requesting user's role is
        below the role the organization or project requires to download debug files, and 404
        if the bundle has no such file.
        """
        if not has_download_permission(request, project):
            return Response(
                {"error": "You don't have the permissions to download this file"}, status=403
            )

        try:
            file_path = base64.urlsafe_b64decode(file_id).decode()
        except (binascii.Error, UnicodeDecodeError):
            return Response(
                {"error": f"The file_id {file_id} is invalid"},
                status=400,
            )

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
            archive = ArtifactBundleArchive(artifact_bundle.get_file(), build_memory_map=False)
        except Exception as exc:
            sentry_sdk.capture_exception(exc)
            return Response(
                {"error": f"The artifact bundle {artifact_bundle.bundle_id} can't be opened"},
                status=400,
            )

        return self.download_file_from_artifact_bundle(file_path, archive)
