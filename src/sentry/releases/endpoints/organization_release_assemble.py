from typing import NotRequired, TypedDict

import jsonschema
import meteorjson as orjson
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import (
    OrganizationArtifactPermission,
    OrganizationReleasesBaseEndpoint,
)
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.parameters import GlobalParams, ReleaseParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.organization import Organization
from sentry.models.release import Release
from sentry.tasks.assemble import (
    AssembleTask,
    ChunkFileState,
    get_assemble_status,
    set_assemble_status,
)
from sentry.utils import metrics


class OrganizationReleaseAssembleSerializer(serializers.Serializer):
    checksum = serializers.RegexField(
        r"^[0-9a-f]{40}$",
        required=True,
        help_text="The SHA1 checksum of the assembled artifact bundle.",
    )
    chunks = serializers.ListField(
        child=serializers.RegexField(r"^[0-9a-f]{40}$"),
        required=True,
        help_text="The SHA1 checksums of the chunks the bundle is assembled from.",
    )


class ReleaseAssembleResponse(TypedDict):
    state: str
    detail: NotRequired[str | None]
    missingChunks: list[str]


class _AssembleErrorResponse(TypedDict):
    error: str


@extend_schema(tags=["Releases"])
@cell_silo_endpoint
class OrganizationReleaseAssembleEndpoint(OrganizationReleasesBaseEndpoint):
    owner = ApiOwner.COMMUNITY
    permission_classes = (OrganizationArtifactPermission,)
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }

    @extend_schema(
        operation_id="Assemble a Release Artifact Bundle",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, ReleaseParams.VERSION],
        request=OrganizationReleaseAssembleSerializer,
        responses={
            200: inline_sentry_response_serializer(
                "ReleaseAssembleResponse", ReleaseAssembleResponse
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def post(
        self, request: Request, organization: Organization, version: str
    ) -> Response[ReleaseAssembleResponse] | Response[_AssembleErrorResponse]:
        """
        Assemble an artifact bundle from previously uploaded chunks and merge it into the
        release. Returns the current assembly state.
        """
        try:
            release = Release.objects.get(organization_id=organization.id, version=version)
        except Release.DoesNotExist:
            raise ResourceDoesNotExist

        if not self.has_release_permission(
            request, organization, release, require_all_projects=True
        ):
            raise ResourceDoesNotExist

        schema = {
            "type": "object",
            "properties": {
                "checksum": {"type": "string", "pattern": "^[0-9a-f]{40}$"},
                "chunks": {
                    "type": "array",
                    "items": {"type": "string", "pattern": "^[0-9a-f]{40}$"},
                },
            },
            "required": ["checksum", "chunks"],
            "additionalProperties": False,
        }

        try:
            data = orjson.loads(request.body)
            jsonschema.validate(data, schema)
        except jsonschema.ValidationError as e:
            return Response({"error": str(e).splitlines()[0]}, status=400)
        except Exception:
            return Response({"error": "Invalid json body"}, status=400)

        checksum = data.get("checksum", None)
        chunks = data.get("chunks", [])

        # NOTE: this list of projects can be further refined based on the
        # `project` embedded in the bundle manifest.
        project_ids = [project.id for project in release.projects.all()]
        metrics.incr("sourcemaps.upload.release_as_artifact_bundle")

        state, detail = get_assemble_status(AssembleTask.ARTIFACT_BUNDLE, organization.id, checksum)
        if state == ChunkFileState.OK:
            return Response({"state": state, "detail": None, "missingChunks": []}, status=200)
        elif state is not None:
            return Response({"state": state, "detail": detail, "missingChunks": []})

        # There is neither a known file nor a cached state, so we will
        # have to create a new file.  Assure that there are checksums.
        # If not, we assume this is a poll and report NOT_FOUND
        if not chunks:
            return Response({"state": ChunkFileState.NOT_FOUND, "missingChunks": []}, status=200)

        set_assemble_status(
            AssembleTask.ARTIFACT_BUNDLE, organization.id, checksum, ChunkFileState.CREATED
        )

        from sentry.tasks.assemble import assemble_artifacts

        assemble_artifacts.apply_async(
            kwargs={
                "org_id": organization.id,
                "version": version,
                "checksum": checksum,
                "chunks": chunks,
                # NOTE: The `dist` is embedded in the Bundle manifest and optional here.
                # It will be backfilled from the manifest within the `assemble_artifacts` task.
                "project_ids": project_ids,
                "is_release_bundle_migration": True,
            }
        )

        return Response({"state": ChunkFileState.CREATED, "missingChunks": []}, status=200)
