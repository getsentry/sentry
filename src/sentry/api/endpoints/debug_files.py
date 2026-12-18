import logging
import posixpath
import re
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence, Set
from contextlib import closing
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, NotRequired, TypedDict, TypeGuard, cast

import jsonschema
import meteorjson as orjson
from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError, router
from django.db.models import Case, Exists, F, IntegerField, Q, QuerySet, TextField, Value, When
from django.http import Http404, HttpResponse, HttpResponseRedirect, StreamingHttpResponse
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from objectstore_client import RequestError
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from symbolic.debuginfo import normalize_debug_id
from symbolic.exceptions import SymbolicError
from urllib3.exceptions import HTTPError

from sentry.apidocs.response_types import DetailResponse

if TYPE_CHECKING:
    from django_stubs_ext import WithAnnotations

from sentry import ratelimits
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectArtifactPermission, ProjectEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.helpers.deprecation import deprecated
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.debug_file import DebugFileSerializerResponse
from sentry.api.utils import to_valid_int_id
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.dsym_examples import DebugFileExamples
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.access import Access
from sentry.auth.superuser import is_active_superuser
from sentry.auth.system import is_system_auth
from sentry.constants import (
    DEBUG_FILES_ROLE_DEFAULT,
    KNOWN_DIF_FORMATS,
    RELEASE_FILES_API_DEPRECATION_DATE,
)
from sentry.debug_files.debug_files import maybe_renew_debug_files
from sentry.debug_files.upload import find_missing_chunks
from sentry.lang.native.sources import record_last_upload
from sentry.models.debugfile import (
    SHADER_GROUP_MAX_LENGTH,
    ProguardArtifactRelease,
    ProjectDebugFile,
    build_proguard_reupload_dif_meta,
    clean_redundant_difs,
    create_files_from_dif_zip,
    find_existing_dif,
    get_debug_id_from_dif_request,
    get_dif_download_filename,
    normalize_shader_code_id,
    wasm_legacy_code_id,
    wasm_legacy_debug_id,
)
from sentry.models.files.file import File
from sentry.models.project import Project
from sentry.models.release import Release, get_artifact_counts
from sentry.models.releasefile import ReleaseFile
from sentry.roles import organization_roles
from sentry.tasks.assemble import (
    AssembleTask,
    ChunkFileState,
    get_assemble_status,
    set_assemble_status,
)
from sentry.utils import metrics
from sentry.utils.db import atomic_transaction

logger = logging.getLogger("sentry.api")
ERR_FILE_EXISTS = "A file matching this debug identifier already exists"
DIF_MIMETYPES = {v: k for k, v in KNOWN_DIF_FORMATS.items()}
_release_suffix = re.compile(r"^(.*)\s+\(([^)]+)\)\s*$")


class _ReleaseRow(TypedDict):
    id: int
    version: str
    date_added: datetime


def upload_from_request(request: Request, project: Project) -> Response:
    fileobj = request.data.get("file")
    if not isinstance(fileobj, UploadedFile):
        return Response({"detail": "Missing uploaded file"}, status=400)
    files = create_files_from_dif_zip(fileobj, project=project)
    return Response(serialize(files, request.user), status=201)


def has_download_permission(request: Request, project: Project) -> bool:
    if is_system_auth(request.auth) or is_active_superuser(request):
        return True

    if not request.user.is_authenticated:
        return False

    organization = project.organization
    required_role = (
        project.get_option("sentry:debug_files_role")
        or organization.get_option("sentry:debug_files_role")
        or DEBUG_FILES_ROLE_DEFAULT
    )

    if request.user.is_sentry_app:
        if organization_roles.can_manage("member", required_role):
            return request.access.has_scope("project:read")
        else:
            return request.access.has_scope("project:write")

    current_role = request.access.role
    if current_role is None:
        return False

    if organization_roles.can_manage(current_role, required_role):
        return True

    # There's an edge case where a team admin is an org member but the required
    # role is org admin. In that case, the team admin should be able to download.
    return required_role == "admin" and request.access.has_project_scope(project, "project:write")


def _has_delete_permission(access: Access, project: Project) -> bool:
    if access.has_scope("project:write"):
        return True
    return access.has_project_scope(project, "project:write")


@cell_silo_endpoint
class ProguardArtifactReleasesEndpoint(ProjectEndpoint):
    owner = ApiOwner.OWNERS_INGEST
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
        "POST": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (ProjectArtifactPermission,)

    def post(self, request: Request, project: Project) -> Response:
        release_name = request.data.get("release_name")
        proguard_uuid = request.data.get("proguard_uuid")

        missing_fields = []
        if not release_name:
            missing_fields.append("release_name")
        if not proguard_uuid:
            missing_fields.append("proguard_uuid")

        if missing_fields:
            error_message = f"Missing required fields: {', '.join(missing_fields)}"
            return Response(data={"error": error_message}, status=status.HTTP_400_BAD_REQUEST)

        assert release_name is not None and proguard_uuid is not None

        try:
            uuid.UUID(proguard_uuid)
        except ValueError:
            return Response(
                data={"error": "Invalid proguard_uuid"}, status=status.HTTP_400_BAD_REQUEST
            )

        proguard_uuid = str(proguard_uuid)

        difs = ProjectDebugFile.objects.find_by_debug_ids(project, [proguard_uuid])
        if not difs:
            return Response(
                data={"error": "No matching proguard mapping file with this uuid found"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            ProguardArtifactRelease.objects.create(
                organization_id=project.organization_id,
                project_id=project.id,
                release_name=release_name,
                project_debug_file=difs[proguard_uuid],
                proguard_uuid=proguard_uuid,
            )
            return Response(status=status.HTTP_201_CREATED)
        except IntegrityError:
            return Response(
                data={
                    "error": "Proguard artifact release with this name in this project already exists."
                },
                status=status.HTTP_409_CONFLICT,
            )

    def get(self, request: Request, project: Project) -> Response:
        """
        List a Project's Proguard Associated Releases
        ````````````````````````````````````````

        Retrieve a list of associated releases for a given Proguard File.

        :pparam string organization_id_or_slug: the id or slug of the organization the
                                          file belongs to.
        :pparam string project_id_or_slug: the id or slug of the project to list the
                                     DIFs of.
        :qparam string proguard_uuid: the uuid of the Proguard file.
        :auth: required
        """

        proguard_uuid = request.GET.get("proguard_uuid")
        releases = None
        if proguard_uuid:
            releases = ProguardArtifactRelease.objects.filter(
                organization_id=project.organization_id,
                project_id=project.id,
                proguard_uuid=proguard_uuid,
            ).values_list("release_name", flat=True)
        return Response({"releases": releases})


DSYM_QUERY_PARAM = OpenApiParameter(
    name="query",
    location="query",
    required=False,
    type=str,
    description="Substring filter matched against object name, debug ID, code ID, CPU name, and file headers.",
)

DSYM_DEBUG_ID_PARAM = OpenApiParameter(
    name="debug_id",
    location="query",
    required=False,
    type=str,
    description="Filter results to debug information files matching the given debug ID.",
)

DSYM_CODE_ID_PARAM = OpenApiParameter(
    name="code_id",
    location="query",
    required=False,
    type=str,
    description="Filter results to debug information files matching the given code ID.",
)

DSYM_FILE_FORMATS_PARAM = OpenApiParameter(
    name="file_formats",
    location="query",
    required=False,
    many=True,
    type=str,
    description="Restrict results to one or more file formats.",
)


def code_id_queries(code_id: str) -> list[tuple[Q, str]]:
    """Returns a list of queries that, for a given code ID:
       1. compare it to the `code_id` field.
       2. compare it to the `wasm_legacy_code_id` field.
       3. compare the corresponding "legacy" code ID to the `code_id` field, if it is defined.

    This exists to deal with a longstanding bug in both `symbolic` and the JS SDK that caused
    code and debug IDs to be read incorrectly from WASM files. By querying the `wasm_legacy_code_id`
    field, we catch cases where the file is uploaded with the correct ID, but the event still contains
    the incorrect one. By computing the legacy code ID and comparing it to `code_id`, we catch the
    converse case.

    Clauses (2) and (3) are only relevant for WASM files. No non-WASM file has a
    `wasm_legacy_code_id`, and the "legacy" code ID is extremely unlikely to be a match for
    any file that never suffered from the WASM build ID bug.

    The second component of every returned pair is a query name for metrics purposes.
    """

    qs = [
        (Q(code_id__exact=code_id), "default"),
        (Q(wasm_legacy_code_id__exact=code_id), "stored_legacy"),
    ]

    if legacy_id := wasm_legacy_code_id(code_id):
        qs.append((Q(code_id__exact=legacy_id), "computed_legacy"))

    return qs


def debug_id_queries(debug_id: str) -> list[tuple[Q, str]]:
    """Returns a list of queries that, for a given debug ID:
       1. compare it to the `debug_id` field.
       2. compare it to the `wasm_legacy_debug_id` field.
       3. compare the corresponding "legacy" debug ID to the `debug_id` field, if it is defined.

    This exists to deal with a longstanding bug in both `symbolic` and the JS SDK that caused
    code and debug IDs to be read incorrectly from WASM files. By querying the `wasm_legacy_debug_id`
    field, we catch cases where the file is uploaded with the correct ID, but the event still contains
    the incorrect one. By computing the legacy debug ID and comparing it to `debug_id`, we catch the
    converse case.

    Clauses (2) and (3) are only relevant for WASM files. No non-WASM file has a
    `wasm_legacy_debug_id`, and the "legacy" debug ID is extremely unlikely to be a match for
    any file that never suffered from the WASM build ID bug.

    The second component of every returned pair is a query name for metrics purposes.
    """

    qs = [
        (Q(debug_id__exact=debug_id), "default"),
        (Q(wasm_legacy_debug_id__exact=debug_id), "stored_legacy"),
    ]

    if legacy_id := wasm_legacy_debug_id(debug_id):
        qs.append((Q(debug_id__exact=legacy_id), "computed_legacy"))

    return qs


@extend_schema(tags=["Projects"])
@cell_silo_endpoint
class DebugFilesEndpoint(ProjectEndpoint):
    owner = ApiOwner.OWNERS_INGEST
    publish_status = {
        "DELETE": ApiPublishStatus.PRIVATE,
        "GET": ApiPublishStatus.PUBLIC,
        "POST": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (ProjectArtifactPermission,)

    def download(
        self, debug_file_id: int, project: Project
    ) -> HttpResponse | StreamingHttpResponse:
        rate_limited = ratelimits.backend.is_limited(
            project=project,
            key=f"rl:DSymFilesEndpoint:download:{debug_file_id}:{project.id}",
            limit=10,
        )
        if rate_limited:
            logger.info(
                "notification.rate_limited",
                extra={"project_id": project.id, "project_debug_file_id": debug_file_id},
            )
            return HttpResponse({"Too many download requests"}, status=429)

        debug_file = ProjectDebugFile.objects.get_or_none(id=debug_file_id, project_id=project.id)

        if debug_file is None:
            raise Http404

        if debug_file.uses_objectstore_for_read():
            return HttpResponseRedirect(debug_file.get_objectstore_presigned_url(self.request))

        try:
            fp = debug_file.get_file()

            def stream_debug_file() -> Iterator[bytes]:
                try:
                    yield from iter(lambda: fp.read(4096), b"")
                finally:
                    fp.close()

            response = StreamingHttpResponse(
                stream_debug_file(), content_type="application/octet-stream"
            )
            response["Content-Length"] = debug_file.get_file_size()
            response["Content-Disposition"] = (
                f'attachment; filename="{posixpath.basename(debug_file.debug_id)}{debug_file.file_extension}"'
            )
            return response
        except (OSError, RequestError, Project.DoesNotExist, HTTPError):
            raise Http404

    @extend_schema(
        operation_id="listProjectDebugFiles",
        summary="List a Project's Debug Information Files",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            DSYM_QUERY_PARAM,
            DSYM_DEBUG_ID_PARAM,
            DSYM_CODE_ID_PARAM,
            DSYM_FILE_FORMATS_PARAM,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ListProjectDebugFilesResponse", list[DebugFileSerializerResponse]
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=DebugFileExamples.LIST_PROJECT_DEBUG_FILES,
    )
    def get(
        self, request: Request, project: Project
    ) -> (
        Response[list[DebugFileSerializerResponse]]
        | Response[DetailResponse]
        | HttpResponse
        | StreamingHttpResponse
    ):
        """
        Retrieve a list of debug information files for a given project.
        """
        download_requested = request.GET.get("id") is not None
        if download_requested and has_download_permission(request, project):
            return self.download(to_valid_int_id("id", request.GET["id"], raise_404=True), project)
        elif download_requested:
            return Response(status=403)

        code_id = request.GET.get("code_id")
        debug_id = request.GET.get("debug_id")
        query = request.GET.get("query")
        file_formats = request.GET.getlist("file_formats")

        # If this query contains a debug identifier, normalize it to allow for
        # more lenient queries (e.g. supporting Breakpad ids). Use the index to
        # speed up such queries.
        if query and len(query) <= 45 and not debug_id:
            try:
                debug_id = normalize_debug_id(query.strip())
            except SymbolicError:
                pass

        q = Q(project_id=project.id)
        if file_formats:
            file_format_q = Q()
            for file_format in file_formats:
                known_file_format = DIF_MIMETYPES.get(file_format)
                if known_file_format:
                    file_format_q |= Q(file__headers__icontains=known_file_format) | Q(
                        content_type__icontains=known_file_format
                    )
            q &= file_format_q

        # If we have at least one of debug_id or code_id, use them to build the queryset
        if debug_id or code_id:
            # Be lenient when searching for debug files, check either for a matching debug id
            # or a matching code id. We only fallback to code id if there is no debug id match.
            # While both identifiers should be unique, in practice they are not and the debug id
            # yields better results.
            #
            # Ideally debug- and code-id yield the same files, but especially on Windows it is possible
            # that the debug id does not perfectly match due to 'age' differences, but the code-id
            # will match.
            debug_id_qs = (
                ProjectDebugFile.objects.none()
                .select_related("file")
                .annotate(
                    lookup_method=Value(None, output_field=TextField()),
                    lookup_id=Value(None, output_field=TextField()),
                )
            )
            if debug_id:
                for debug_id_q, method in debug_id_queries(debug_id):
                    debug_id_qs = debug_id_qs.union(
                        ProjectDebugFile.objects.filter(debug_id_q & q)
                        .select_related("file")
                        .annotate(
                            lookup_method=Value(method, output_field=TextField()),
                            lookup_id=Value("debug_id", output_field=TextField()),
                        )
                    )

            code_id_qs = (
                ProjectDebugFile.objects.none()
                .select_related("file")
                .annotate(
                    lookup_method=Value(None, output_field=TextField()),
                    lookup_id=Value(None, output_field=TextField()),
                )
            )
            if code_id:
                for code_id_q, method in code_id_queries(code_id):
                    code_id_qs = code_id_qs.union(
                        ProjectDebugFile.objects.filter(
                            code_id_q
                            & q
                            # Only return any code id matches if there are *no* debug id matches.
                            #
                            # If we have no debug_id, debug_id_qs is the empty qs, so this always
                            # succeeds.
                            & ~Exists(debug_id_qs)
                        )
                        .select_related("file")
                        .annotate(
                            lookup_method=Value(method, output_field=TextField()),
                            lookup_id=Value("code_id", output_field=TextField()),
                        )
                    )

            queryset = debug_id_qs.union(code_id_qs)
        elif query:
            query_q = (
                Q(object_name__icontains=query)
                | Q(debug_id__icontains=query)
                | Q(code_id__icontains=query)
                | Q(wasm_legacy_debug_id__icontains=query)
                | Q(wasm_legacy_code_id__icontains=query)
                | Q(cpu_name__icontains=query)
                | Q(file__headers__icontains=query)
                | Q(content_type__icontains=query)
            )

            known_file_format = DIF_MIMETYPES.get(query)
            if known_file_format:
                query_q |= Q(file__headers__icontains=known_file_format) | Q(
                    content_type__icontains=known_file_format
                )

            queryset = (
                ProjectDebugFile.objects.filter(query_q & q)
                .select_related("file")
                .annotate(
                    lookup_method=Value(None, output_field=TextField()),
                    lookup_id=Value(None, output_field=TextField()),
                )
            )
        else:
            queryset = (
                ProjectDebugFile.objects.filter(q)
                .select_related("file")
                .annotate(
                    lookup_method=Value(None, output_field=TextField()),
                    lookup_id=Value(None, output_field=TextField()),
                )
            )

        def on_results(
            difs: Sequence[ProjectDebugFile],
        ) -> list[DebugFileSerializerResponse]:
            # NOTE: we are only refreshing files if there is direct query for specific files
            if (debug_id or code_id) and not query and not file_formats:
                maybe_renew_debug_files(difs)

            # Count how many debug files were found using which ID ("debug_id" or "code_id")
            # and method ("default", "stored_legacy", or "computed_legacy"; see `debug_id_queries`).
            for d in difs:
                try:
                    lookup_method = d.lookup_method  # type: ignore[attr-defined]
                    lookup_id = d.lookup_id  # type: ignore[attr-defined]
                    if lookup_method and lookup_id:
                        metrics.incr(
                            "debug_files.lookup.success",
                            tags={"method": lookup_method, "id": lookup_id},
                        )
                except AttributeError:
                    pass

            serialized: list[DebugFileSerializerResponse] = serialize(difs, request.user)
            return serialized

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by="-id",
            paginator_cls=OffsetPaginator,
            default_per_page=20,
            on_results=on_results,
        )

    def delete(self, request: Request, project: Project) -> Response:
        """
        Delete a specific Project's Debug Information File
        ```````````````````````````````````````````````````

        Delete a debug information file for a given project.

        :pparam string organization_id_or_slug: the id or slug of the organization the
                                          file belongs to.
        :pparam string project_id_or_slug: the id or slug of the project to delete the
                                     DIF.
        :qparam string id: The id of the DIF to delete.
        :auth: required
        """
        debug_file_id = request.GET.get("id")
        if debug_file_id and _has_delete_permission(request.access, project):
            validated_id = to_valid_int_id("id", debug_file_id, raise_404=True)
            with atomic_transaction(using=router.db_for_write(File)):
                debug_file = (
                    ProjectDebugFile.objects.filter(id=validated_id, project_id=project.id)
                    .select_related("file")
                    .get_or_none()
                )
                if debug_file is not None:
                    debug_file.delete()
                    return Response(status=204)

        return Response(status=404)

    def post(self, request: Request, project: Project) -> Response:
        """
        Upload a New File
        `````````````````

        Upload a new debug information file for the given release.

        Unlike other API requests, files must be uploaded using the
        traditional multipart/form-data content-type.

        Requests to this endpoint should use the region-specific domain
        eg. `us.sentry.io` or `de.sentry.io`

        The file uploaded is a zip archive of a Apple .dSYM folder which
        contains the individual debug images.  Uploading through this endpoint
        will create different files for the contained images.

        :pparam string organization_id_or_slug: the id or slug of the organization the
                                          release belongs to.
        :pparam string project_id_or_slug: the id or slug of the project to change the
                                     release of.
        :param file file: the multipart encoded file.
        :auth: required
        """
        return upload_from_request(request, project=project)


@cell_silo_endpoint
class UnknownDebugFilesEndpoint(ProjectEndpoint):
    owner = ApiOwner.OWNERS_INGEST
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (ProjectArtifactPermission,)

    def get(self, request: Request, project: Project) -> Response:
        checksums = request.GET.getlist("checksums")
        missing = ProjectDebugFile.objects.find_missing(checksums, project=project)
        return Response({"missing": missing})


@cell_silo_endpoint
class AssociateDSymFilesEndpoint(ProjectEndpoint):
    owner = ApiOwner.OWNERS_INGEST
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (ProjectArtifactPermission,)

    # Legacy endpoint, kept for backwards compatibility
    def post(self, request: Request, project: Project) -> Response:
        return Response({"associatedDsymFiles": []})


class AssembleRequestFile(TypedDict):
    """One file entry from the DIF assemble request body."""

    name: str
    chunks: list[str]
    debug_id: NotRequired[str]
    code_id: NotRequired[str]
    shader_group: NotRequired[str]


AssembleRequestPayload = dict[str, AssembleRequestFile]
"""Mapping from file checksums to the corresponding assemble request payload."""


_SHA1_PATTERN = "^[0-9a-f]{40}$"

# One file in the assemble request. Shared by validation and the OpenAPI schema.
_ASSEMBLE_REQUEST_FILE_SCHEMA: dict[str, object] = {
    "type": "object",
    "required": ["name", "chunks"],
    "properties": {
        "name": {
            "type": "string",
            "description": "The file name. A ProGuard mapping without `debug_id` can carry it in the name, as in `/proguard/mapping-<uuid>.txt`.",
        },
        "debug_id": {
            "type": "string",
            "pattern": "^[A-Fa-f0-9-]+$",
            "description": "The debug ID to store the file under, overriding the one read from the file.",
        },
        "code_id": {
            "type": "string",
            "pattern": "^[A-Fa-f0-9]+$",
            "description": "The code ID to store the file under, for file types the server cannot read it from.",
        },
        "shader_group": {
            "type": "string",
            "maxLength": SHADER_GROUP_MAX_LENGTH,
            "description": "For `dxil` files: the shader group the binary belongs to, as recorded by the engine's shader symbol export.",
        },
        "chunks": {
            "type": "array",
            "items": {"type": "string", "pattern": _SHA1_PATTERN},
            "description": "The SHA-1 checksums of the file's chunks, in order. Upload missing chunks with the chunk upload endpoint. Send an empty list to poll the file's state.",
        },
    },
    "additionalProperties": True,
}

_ASSEMBLE_REQUEST_SCHEMA: dict[str, object] = {
    "type": "object",
    "patternProperties": {_SHA1_PATTERN: _ASSEMBLE_REQUEST_FILE_SCHEMA},
    "additionalProperties": False,
}

# OpenAPI 3.0 has no patternProperties, so the docs describe the checksum keys in prose.
_ASSEMBLE_REQUEST_OPENAPI_SCHEMA: dict[str, object] = {
    "type": "object",
    "description": "The files to assemble, keyed by the SHA-1 checksum of each whole file.",
    "additionalProperties": _ASSEMBLE_REQUEST_FILE_SCHEMA,
}


class DifAssembleFileResponse(TypedDict):
    # One of the ChunkFileState values: ok, not_found, created, assembling, or error.
    state: Annotated[
        str, ApiDescription("State of the file: ok, not_found, created, assembling or error")
    ]
    missingChunks: Annotated[
        list[str], ApiDescription("Checksums of the chunks the server doesn't have yet")
    ]
    detail: NotRequired[
        Annotated[str | None, ApiDescription("Error message when the state is error")]
    ]
    dif: NotRequired[
        Annotated[
            DebugFileSerializerResponse,
            ApiDescription("Debug file created from the chunks. Only set when the state is ok"),
        ]
    ]


class _AssembleErrorResponse(TypedDict):
    error: str


def parse_assemble_request_payload(body: bytes) -> AssembleRequestPayload:
    """Parse and validate the DIF assemble request body."""
    payload_obj: object = orjson.loads(body)
    jsonschema.validate(payload_obj, _ASSEMBLE_REQUEST_SCHEMA)
    return cast(AssembleRequestPayload, payload_obj)


def get_file_info(file: AssembleRequestFile) -> tuple[str, str | None, list[str]]:
    """
    Extracts file information from one assemble payload.
    """
    name = file["name"]
    debug_id = file.get("debug_id")
    chunks = file["chunks"]

    return name, debug_id, chunks


def _cached_dif_lacks_shader_metadata(file: AssembleRequestFile, detail: object) -> bool:
    """The request has a shader group or a shader code id that the cached file does not."""
    cached = detail if isinstance(detail, Mapping) else {}
    data = cached.get("data")
    lacks_group = bool(file.get("shader_group")) and not (
        isinstance(data, Mapping) and data.get("shader_group")
    )
    lacks_code_id = normalize_shader_code_id(file.get("code_id")) is not None and not cached.get(
        "codeId"
    )
    return lacks_group or lacks_code_id


def batch_assemble(
    project: Project, files: AssembleRequestPayload
) -> dict[str, DifAssembleFileResponse]:
    """
    Performs assembling in a batch fashion, issuing queries that span multiple files.
    """
    files_to_check = files.copy()
    file_response: dict[str, DifAssembleFileResponse] = {}

    # 1. Exclude all files that already have an assemble status.
    for checksum, file in list(files_to_check.items()):
        # First, check the cached assemble status. During assembling, a
        # `ProjectDebugFile` will be created, and we need to prevent a race
        # condition.
        state, detail = get_assemble_status(AssembleTask.DIF, project.id, checksum)
        requested_debug_id = _get_requested_debug_id(file)
        cached_debug_id = detail.get("uuid") if isinstance(detail, Mapping) else None

        # A shader group or code id the cached file lacks goes through the database
        # lookup below, so it can be stored on the already assembled file.
        if (
            state == ChunkFileState.OK
            and not _cached_dif_lacks_shader_metadata(file, detail)
            and not _is_proguard_reupload_clone_request(
                file=file,
                requested_debug_id=requested_debug_id,
                selected_debug_id=cached_debug_id,
            )
        ):
            file_response[checksum] = {
                "state": state,
                "detail": None,
                "missingChunks": [],
                "dif": cast("DebugFileSerializerResponse", detail),
            }
            files_to_check.pop(checksum)
        elif state is not None and state != ChunkFileState.OK:
            file_response[checksum] = {"state": state, "detail": detail, "missingChunks": []}
            files_to_check.pop(checksum)

    # 2. Check if this project already owns the `ProjectDebugFile` for each file,
    # also create ProGuard reupload clones if applicable.
    requested_debug_ids_by_checksum = {
        checksum: _get_requested_debug_id(file) for checksum, file in files_to_check.items()
    }
    existing_debug_files = _find_existing_debug_files(
        project=project,
        checksums=files_to_check.keys(),
        requested_debug_ids_by_checksum=requested_debug_ids_by_checksum,
    )

    for debug_file in existing_debug_files:
        checksum = debug_file.nonnull_checksum
        file = files_to_check.pop(checksum)
        requested_debug_id = requested_debug_ids_by_checksum[checksum]

        if _is_proguard_reupload_clone_request(
            requested_debug_id=requested_debug_id,
            file=file,
            selected_debug_id=debug_file.debug_id,
        ):
            file_response[checksum] = _clone_proguard_debug_file_for_reupload(
                project=project,
                debug_file=debug_file,
                requested_debug_id=requested_debug_id,
                is_proguard_clone_source=bool(debug_file.proguard_clone_source_match),
            )
            continue

        # A file first uploaded without a manifest entry gets its shader group and
        # code id when it is uploaded again with one; without the code id the
        # shader binary lookup can never find it.
        if debug_file.file_format == "dxil":
            updates: dict[str, Any] = {}
            shader_group = file.get("shader_group")
            if shader_group and not (debug_file.data or {}).get("shader_group"):
                updates["data"] = {**(debug_file.data or {}), "shader_group": shader_group}
            code_id = normalize_shader_code_id(file.get("code_id"))
            if code_id and not debug_file.code_id:
                updates["code_id"] = code_id
            if updates:
                debug_file.update(**updates)

        file_response[checksum] = {
            "state": ChunkFileState.OK,
            "detail": None,
            "missingChunks": [],
            "dif": serialize(debug_file),
        }

    # 3. Compute all the chunks that have to be checked for existence.
    chunks_to_check = {}
    for checksum, file in list(files_to_check.items()):
        name, debug_id, chunks = get_file_info(file)

        # If we don't have any chunks, this is likely a poll request
        # checking for file status, so return NOT_FOUND.
        if not chunks:
            file_response[checksum] = {"state": ChunkFileState.NOT_FOUND, "missingChunks": []}
            files_to_check.pop(checksum)
            continue

        # Map each chunk back to its source file checksum.
        for chunk in chunks:
            chunks_to_check[chunk] = checksum

    # 4. Find missing chunks and group them per checksum.
    all_missing_chunks = find_missing_chunks(project.organization.id, chunks_to_check.keys())

    missing_chunks_per_checksum: dict[str, set[str]] = {}
    for chunk in all_missing_chunks:
        # We access the chunk via `[]` since the chunk must be there since `all_missing_chunks` must be a subset of
        # `chunks_to_check.keys()`.
        missing_chunks_per_checksum.setdefault(chunks_to_check[chunk], set()).add(chunk)

    # 5. Report missing chunks per checksum.
    for checksum, missing_chunks in missing_chunks_per_checksum.items():
        file_response[checksum] = {
            "state": ChunkFileState.NOT_FOUND,
            "missingChunks": list(missing_chunks),
        }
        files_to_check.pop(checksum, None)

    from sentry.tasks.assemble import assemble_dif

    # 6. Kickstart async assembling for all remaining chunks that have passed all checks.
    for checksum, file in files_to_check.items():
        # We don't have a state yet, this means we can now start an assemble job in the background and mark
        # this in the state.
        set_assemble_status(AssembleTask.DIF, project.id, checksum, ChunkFileState.CREATED)

        name, debug_id, chunks = get_file_info(file)
        kwargs: dict[str, Any] = {
            "project_id": project.id,
            "name": name,
            "debug_id": debug_id,
            "checksum": checksum,
            "chunks": chunks,
        }
        for key in ("code_id", "shader_group"):
            if key in file:
                kwargs[key] = file[key]
        assemble_dif.apply_async(kwargs=kwargs)

        file_response[checksum] = {"state": ChunkFileState.CREATED, "missingChunks": []}

    return file_response


def _get_requested_debug_id(file: AssembleRequestFile) -> str | None:
    """Returns the effective requested debug ID for one assemble payload.

    This normalizes an explicit ``debug_id`` when present, or derives one from a
    ProGuard-style request name such as ``/proguard/mapping-<uuid>.txt``.
    """
    return get_debug_id_from_dif_request(name=file["name"], debug_id=file.get("debug_id"))


def _is_requested_proguard(file: AssembleRequestFile) -> bool:
    """Returns whether one assemble payload should be treated as a ProGuard request.

    This is true only when the request's effective debug ID comes from a
    ProGuard-style filename, rather than merely from an explicit ``debug_id``.
    """
    name = file["name"]
    requested_debug_id = _get_requested_debug_id(file)
    return (
        requested_debug_id is not None
        and get_debug_id_from_dif_request(name=name, debug_id=None) == requested_debug_id
    )


def _is_proguard_reupload_clone_request(
    requested_debug_id: str | None,
    file: AssembleRequestFile,
    selected_debug_id: str | None,
) -> TypeGuard[str]:
    """Return whether the assemble request should clone a ProGuard debug file."""
    return (
        requested_debug_id is not None
        and requested_debug_id != selected_debug_id
        and _is_requested_proguard(file)
    )


class _DebugFileAnnotations(TypedDict):
    nonnull_checksum: str
    requested_debug_id_match: int
    proguard_clone_source_match: int


def _find_existing_debug_files(
    project: Project,
    checksums: Set[str],
    requested_debug_ids_by_checksum: dict[str, str | None],
) -> "QuerySet[WithAnnotations[ProjectDebugFile, _DebugFileAnnotations]]":
    """Find up to one existing `ProjectDebugFile` row per requested checksum.

    This query is used to determine whether assemble can be satisfied from rows
    that already exist for the project, or whether the request must continue to
    chunk lookup and async assembly.

    It only considers `ProjectDebugFile` rows in the same project and for the
    requested checksums. The result contains at most one row per checksum,
    chosen by SQL ordering plus `distinct("checksum")`.

    Two annotations are added and preserved on the returned rows:

    - `requested_debug_id_match`: `1` when the row exactly matches the
      effective requested debug ID for that checksum, else `0`.
    - `proguard_clone_source_match`: `1` when the row points at a stored
      ProGuard `project.dif` file that is safe to reuse as the source for a
      ProGuard reupload clone, else `0`.

    Rows are ordered so each checksum prefers:

    1. an exact requested debug ID match,
    2. otherwise a valid ProGuard clone source,
    3. otherwise the newest remaining row.

    If no result is returned for a given checksum, no `ProjectDebugFile` rows
    with that checksum exist in the given project.

    Downstream, `batch_assemble` uses that selected row to decide whether the
    checksum is already satisfied, whether a ProGuard alias row should be
    created, or whether the request still needs upload work.
    """
    return (
        ProjectDebugFile.objects.filter(
            project_id=project.id,
            checksum__in=checksums,
            checksum__isnull=False,
        )
        .annotate(
            # Mirror the filtered checksum into an annotated non-null field for type safety.
            nonnull_checksum=F("checksum"),
            requested_debug_id_match=_build_requested_debug_id_match_annotation(
                requested_debug_ids_by_checksum.items()
            ),
            proguard_clone_source_match=_build_proguard_clone_source_annotation(checksums),
        )
        .select_related("file")
        .order_by("checksum", "-requested_debug_id_match", "-proguard_clone_source_match", "-id")
        .distinct("checksum")
    )


def _build_requested_debug_id_match_annotation(
    requested_debug_ids: Iterable[tuple[str, str | None]],
) -> Case:
    """Builds a per-row match score for exact requested debug ID matches.

    The annotation returns ``1`` when a row's ``checksum`` and ``debug_id`` match
    the effective requested debug ID for that checksum, and ``0`` otherwise.
    """
    return Case(
        *[
            When(checksum=checksum, debug_id=debug_id, then=Value(1))
            for checksum, debug_id in requested_debug_ids
            if debug_id is not None
        ],
        default=Value(0),
        output_field=IntegerField(),
    )


def _build_proguard_clone_source_annotation(checksums: Iterable[str]) -> Case:
    """Builds a per-row match score for ProGuard clone-source selection.

    The annotation returns ``1`` when a row belongs to one of the requested
    checksums and is a ProGuard mapping — either via the linked ``File``
    (type ``project.dif`` with matching content-type header) or via the
    Objectstore path (``file`` is NULL, ``content_type`` matches directly).
    It returns ``0`` for all other rows.
    """
    proguard_ct = DIF_MIMETYPES["proguard"]
    return Case(
        When(
            Q(checksum__in=checksums)
            & (
                Q(
                    file__type="project.dif",
                    file__headers={"Content-Type": proguard_ct},
                )
                | Q(file__isnull=True, content_type=proguard_ct)
            ),
            then=Value(1),
        ),
        default=Value(0),
        output_field=IntegerField(),
    )


def _clone_proguard_debug_file_for_reupload(
    project: Project,
    debug_file: ProjectDebugFile,
    requested_debug_id: str,
    is_proguard_clone_source: bool,
) -> DifAssembleFileResponse:
    """Clone a ProGuard debug file row for a reupload and return a batch response.

    ``is_proguard_clone_source`` must reflect the caller's annotation-based
    selection result for whether ``debug_file`` is a valid ProGuard clone source.
    If it is false, this returns an error response payload. Otherwise it creates
    or reuses the ``ProjectDebugFile`` row for ``requested_debug_id`` and
    returns an OK response payload.
    """
    if not is_proguard_clone_source:
        return {
            "state": ChunkFileState.ERROR,
            "detail": "This file is not a ProGuard mapping.",
            "missingChunks": [],
        }

    meta = build_proguard_reupload_dif_meta(debug_file, requested_debug_id)
    checksum = debug_file.get_checksum()

    dif = find_existing_dif(project, meta, checksum)
    if dif is None:
        objectstore_metadata: dict[str, object] = {}
        objectstore_session = None
        storage_path = None
        if debug_file.storage_path is not None:
            content_type = debug_file.get_content_type()
            file_size = debug_file.get_file_size()
            objectstore_session = debug_file.get_objectstore_session()
            with closing(debug_file.get_file()) as source_fileobj:
                storage_path = objectstore_session.put(
                    source_fileobj,
                    content_type=content_type,
                    filename=get_dif_download_filename(meta),
                )

            objectstore_metadata = {
                "storage_path": storage_path,
                "content_type": content_type,
                "file_size": file_size,
                "date_created": timezone.now(),
            }

        try:
            dif = ProjectDebugFile.objects.create(
                file=debug_file.file,
                checksum=checksum,
                debug_id=meta.debug_id,
                code_id=meta.code_id,
                cpu_name=meta.arch,
                object_name="proguard-mapping",
                project_id=project.id,
                data=meta.data,
                **objectstore_metadata,
            )
        except Exception:
            if storage_path is not None:
                assert objectstore_session is not None
                try:
                    objectstore_session.delete(storage_path)
                except Exception:
                    logger.exception(
                        "Failed to clean up Objectstore debug file after database error"
                    )
            raise

        clean_redundant_difs(project, meta.debug_id)
        record_last_upload(project)

    return {
        "state": ChunkFileState.OK,
        "detail": None,
        "missingChunks": [],
        "dif": serialize(dif),
    }


@extend_schema(tags=["Projects"])
@cell_silo_endpoint
class DifAssembleEndpoint(ProjectEndpoint):
    owner = ApiOwner.OWNERS_INGEST
    publish_status = {
        "POST": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    # Assemble state is cached per checksum, so a resend reports it instead of
    # starting a second job.
    idempotent_methods = frozenset({"POST"})
    permission_classes = (ProjectArtifactPermission,)

    @extend_schema(
        operation_id="assembleProjectDebugFiles",
        summary="Assemble Debug Information Files",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, GlobalParams.PROJECT_ID_OR_SLUG],
        request={"application/json": _ASSEMBLE_REQUEST_OPENAPI_SCHEMA},
        responses={
            200: inline_sentry_response_serializer(
                "AssembleProjectDebugFilesResponse", dict[str, DifAssembleFileResponse]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def post(
        self, request: Request, project: Project
    ) -> Response[dict[str, DifAssembleFileResponse]] | Response[_AssembleErrorResponse]:
        """
        Assemble previously uploaded chunks into debug information files.

        The response reports each file's `state`, keyed by the same checksums. If chunks are
        missing, upload them and send the request again. Repeat the request to poll until the
        state is `ok` or `error`. Resending an identical request is safe: a file that is
        already assembling or assembled reports its state instead of starting a new job.
        """
        try:
            files = parse_assemble_request_payload(request.body)
        except jsonschema.ValidationError as e:
            return Response({"error": str(e).splitlines()[0]}, status=400)
        except Exception:
            return Response({"error": "Invalid json body"}, status=400)

        file_response = batch_assemble(project=project, files=files)

        return Response(file_response, status=200)


@cell_silo_endpoint
class SourceMapsEndpoint(ProjectEndpoint):
    owner = ApiOwner.OWNERS_INGEST
    publish_status = {
        "DELETE": ApiPublishStatus.PRIVATE,
        "GET": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (ProjectArtifactPermission,)

    # TODO(FS-678): the Settings > Source Maps UI still calls this. Exempt its requests from
    # brownouts, so the page keeps working and shows the removal date; API callers still get them.
    @deprecated(RELEASE_FILES_API_DEPRECATION_DATE, brownout_exempt="session")
    def get(self, request: Request, project: Project) -> Response:
        """
        List a Project's Source Map Archives
        ````````````````````````````````````

        Retrieve a list of source map archives (releases, later bundles) for a given project.

        :pparam string organization_id_or_slug: the id or slug of the organization the
                                          source map archive belongs to.
        :pparam string project_id_or_slug: the id or slug of the project to list the
                                     source map archives of.
        :qparam string query: If set, this parameter is used to locate source map archives with.
        :auth: required
        """
        query = request.GET.get("query")

        try:
            queryset = Release.objects.filter(
                projects=project, organization_id=project.organization_id
            ).values("id", "version", "date_added")
        except Release.DoesNotExist:
            raise ResourceDoesNotExist

        if query:
            query_q = Q(version__icontains=query)

            suffix_match = _release_suffix.match(query)
            if suffix_match is not None:
                query_q |= Q(version__icontains="%s+%s" % suffix_match.groups())

            queryset = queryset.filter(query_q)

        def expose_release(release: _ReleaseRow, count: int) -> dict[str, object]:
            return {
                "type": "release",
                "id": release["id"],
                "name": release["version"],
                "date": release["date_added"],
                "fileCount": count,
            }

        def serialize_results(
            results: Sequence[_ReleaseRow],
        ) -> list[dict[str, object]]:
            file_count_map = get_artifact_counts([r["id"] for r in results])
            # In case we didn't find a file count for a specific release, we will return -1, signaling to the
            # frontend that this release doesn't have one or more ReleaseFile.
            serialized: list[dict[str, object]] = serialize(
                [expose_release(r, file_count_map.get(r["id"], -1)) for r in results], request.user
            )
            return serialized

        sort_by = request.GET.get("sortBy", "-date_added")
        if sort_by not in {"-date_added", "date_added"}:
            return Response(
                {"error": "You can either sort via 'date_added' or '-date_added'"}, status=400
            )

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by=sort_by,
            paginator_cls=OffsetPaginator,
            default_per_page=10,
            on_results=serialize_results,
        )

    # Deprecated, but never browns out and is never removed (FS-678):
    # - `cleanArtifacts` in webpack-plugin 1.x, bundler plugins < 2.17.0 and vite-plugin-sentry
    #   runs `sentry-cli releases files <release> delete --all`, which sends this DELETE on every
    #   build, and those plugins fail the build on any CLI error, 410 included.
    #   https://github.com/getsentry/sentry-cli/blob/2.58.6/src/api/mod.rs#L659-L680
    # - Once release files are gone, answer 204 and do nothing: artifact bundles never needed
    #   this cleanup.
    # - It stays deprecated so the header, metric and OpenAPI flag still warn other callers and
    #   track usage. Only the 410 is skipped.
    @deprecated(RELEASE_FILES_API_DEPRECATION_DATE, brownout_exempt="all")
    def delete(self, request: Request, project: Project) -> Response:
        """
        Delete an Archive
        ```````````````````````````````````````````````````

        Delete all artifacts inside given archive.

        :pparam string organization_id_or_slug: the id or slug of the organization the
                                            archive belongs to.
        :pparam string project_id_or_slug: the id or slug of the project to delete the
                                        archive of.
        :qparam string name: The name of the archive to delete.
        :auth: required
        """

        archive_name = request.GET.get("name")

        if archive_name:
            with atomic_transaction(using=router.db_for_write(ReleaseFile)):
                try:
                    release = Release.objects.get(
                        organization_id=project.organization_id,
                        projects=project,
                        version=archive_name,
                    )
                except Release.DoesNotExist:
                    raise ResourceDoesNotExist(detail="The provided release does not exist")
                if release is not None:
                    release_files = ReleaseFile.objects.filter(release_id=release.id)
                    release_files.delete()
                    return Response(status=204)

        return Response(status=404)
