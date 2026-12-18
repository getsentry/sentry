from django.http.response import FileResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import (
    OrganizationArtifactPermission,
    OrganizationReleasesBaseEndpoint,
)
from sentry.api.endpoints.debug_files import has_download_permission
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.helpers.deprecation import deprecated
from sentry.api.serializers.models.release_file import ReleaseFileSerializerResponse
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.parameters import GlobalParams, ReleaseParams
from sentry.apidocs.response_types import ValidationErrorResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import RELEASE_FILES_API_DEPRECATION_DATE
from sentry.models.organization import Organization
from sentry.models.release import Release
from sentry.releases.endpoints.project_release_file_details import (
    ReleaseFileDetailsMixin,
    ReleaseFileSerializer,
)


def has_release_download_permission(request: Request, release: Release) -> bool:
    # Release files are shared by every project on the release, so allow the download
    # only if the project-level endpoint would allow it for one of those projects.
    return any(
        has_download_permission(request, project)
        for project in release.projects.select_related("organization")
        if request.access.has_project_access(project)
    )


@extend_schema(tags=["Releases"])
@cell_silo_endpoint
class OrganizationReleaseFileDetailsEndpoint(
    OrganizationReleasesBaseEndpoint, ReleaseFileDetailsMixin
):
    owner = ApiOwner.COMMUNITY
    permission_classes = (OrganizationArtifactPermission,)
    publish_status = {
        "DELETE": ApiPublishStatus.PUBLIC,
        "GET": ApiPublishStatus.PUBLIC,
        "PUT": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset({"PUT"})

    @extend_schema(
        operation_id="getOrganizationReleaseFile",
        deprecated=True,
        summary="Retrieve an Organization Release's File",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            ReleaseParams.VERSION,
            ReleaseParams.FILE_ID,
            OpenApiParameter(
                name="download",
                location="query",
                required=False,
                type=str,
                description="If set, download the file contents instead of returning metadata.",
            ),
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ReleaseFileResponse", ReleaseFileSerializerResponse
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    @deprecated(RELEASE_FILES_API_DEPRECATION_DATE)
    def get(
        self, request: Request, organization: Organization, version: str, file_id: str
    ) -> Response[ReleaseFileSerializerResponse] | FileResponse | Response[None]:
        """
        Return metadata for an individual file within a release. Does not return the file
        contents unless `download` is set.
        """
        try:
            release = Release.objects.get(organization_id=organization.id, version=version)
        except Release.DoesNotExist:
            raise ResourceDoesNotExist

        if not self.has_release_permission(request, organization, release):
            raise ResourceDoesNotExist

        return self.get_releasefile(
            request,
            release,
            file_id,
            check_permission_fn=lambda: has_release_download_permission(request, release),
        )

    @extend_schema(
        operation_id="updateOrganizationReleaseFile",
        deprecated=True,
        summary="Update an Organization Release File",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, ReleaseParams.VERSION, ReleaseParams.FILE_ID],
        request=ReleaseFileSerializer,
        responses={
            200: inline_sentry_response_serializer(
                "ReleaseFileResponse", ReleaseFileSerializerResponse
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    @deprecated(RELEASE_FILES_API_DEPRECATION_DATE)
    def put(
        self, request: Request, organization: Organization, version: str, file_id: str
    ) -> Response[ReleaseFileSerializerResponse] | Response[ValidationErrorResponse]:
        """
        Update metadata of an existing release file. Currently only the name of the file
        can be changed.
        """
        try:
            release = Release.objects.get(organization_id=organization.id, version=version)
        except Release.DoesNotExist:
            raise ResourceDoesNotExist

        if not self.has_release_permission(
            request, organization, release, require_all_projects=True
        ):
            raise ResourceDoesNotExist

        return self.update_releasefile(request, release, file_id)

    @extend_schema(
        operation_id="deleteOrganizationReleaseFile",
        deprecated=True,
        summary="Delete an Organization Release's File",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, ReleaseParams.VERSION, ReleaseParams.FILE_ID],
        responses={
            204: RESPONSE_NO_CONTENT,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    @deprecated(RELEASE_FILES_API_DEPRECATION_DATE)
    def delete(
        self, request: Request, organization: Organization, version: str, file_id: str
    ) -> Response[None]:
        """
        Permanently remove a file from a release. Also removes the physical file from
        storage.
        """
        try:
            release = Release.objects.get(organization_id=organization.id, version=version)
        except Release.DoesNotExist:
            raise ResourceDoesNotExist

        if not self.has_release_permission(
            request, organization, release, require_all_projects=True
        ):
            raise ResourceDoesNotExist

        return self.delete_releasefile(release, file_id)
