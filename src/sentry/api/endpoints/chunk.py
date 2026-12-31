import logging
import re
from collections.abc import Iterator
from gzip import BadGzipFile, GzipFile
from io import BytesIO
from tempfile import SpooledTemporaryFile
from typing import Annotated, Protocol, TypedDict

import zstandard
from django.conf import settings
from django.core.files import File
from django.core.files.uploadedfile import UploadedFile
from django.urls import reverse
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from sentry import options
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationArtifactPermission, OrganizationEndpoint
from sentry.api.utils import generate_locality_url
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_SUCCESS,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.files.fileblob import FileBlob
from sentry.models.files.utils import MAX_FILE_SIZE
from sentry.models.organization import Organization
from sentry.organizations.services.organization.model import (
    RpcOrganization,
    RpcUserOrganizationContext,
)
from sentry.preprod.authentication import LaunchpadRpcSignatureAuthentication
from sentry.ratelimits.config import RateLimitConfig
from sentry.utils.http import absolute_uri

MAX_CHUNKS_PER_REQUEST = 64
MAX_REQUEST_SIZE = 32 * 1024 * 1024
MAX_CONCURRENCY = settings.DEBUG and 1 or 8
DECOMPRESS_READ_SIZE = 256 * 1024
HASH_ALGORITHM = "sha1"
SENTRYCLI_SEMVER_RE = re.compile(r"^sentry-cli\/(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)")
API_PREFIX = "/api/0"
# IMPORTANT: All values in CHUNK_UPLOAD_ACCEPT must be maintained for backwards compatibility
# with Sentry CLI 2.x and older. Sentry CLI 3.x completely ignores the CHUNK_UPLOAD_ACCEPT
# field (starting with 3.1.0), but older CLI versions still depend on these values being
# present in the server's response. Removing any of these values would break functionality
# for CLI 2.x and older.
CHUNK_UPLOAD_ACCEPT = (
    "debug_files",  # DIF assemble
    "release_files",  # Release files assemble
    "pdbs",  # PDB upload and debug id override
    "sources",  # Source artifact bundle upload
    "bcsymbolmaps",  # BCSymbolMaps and associated PLists/UuidMaps
    "il2cpp",  # Il2cpp LineMappingJson files
    "portablepdbs",  # Portable PDB debug file
    "artifact_bundles",  # Artifact Bundles for JavaScript Source Maps
    "artifact_bundles_v2",  # The `assemble` endpoint will check for missing chunks
    "proguard",  # Chunk-uploaded proguard mappings
    "preprod_artifacts",  # Preprod artifacts (mobile builds, etc.)
    "dartsymbolmap",  # Dart/Flutter symbol mapping files
)

CHUNK_UPLOAD_COMPRESSION = ("gzip", "zstd")


class ChunkTooLarge(OSError):
    """Raised when a (possibly decompressed) chunk exceeds the per-chunk size limit."""


class _ChunkReader(Protocol):
    def read(self, size: int) -> bytes: ...


def _read_bounded(reader: _ChunkReader, limit: int) -> bytes:
    """Read up to ``limit`` bytes from ``reader``; raise :class:`ChunkTooLarge` if more.

    Loops until the reader signals EOF or we exceed ``limit``. The loop matters
    for ``ZstdDecompressor.stream_reader``, which may short-read when its
    underlying source does (a real file-backed ``TemporaryUploadedFile`` can);
    without looping, a bomb payload that happens to short-read past the cap
    could slip through. Peak memory stays bounded at ``limit + 1`` bytes.
    """
    buf = bytearray()
    while True:
        chunk = reader.read(limit + 1 - len(buf))
        if not chunk:
            return bytes(buf)
        buf.extend(chunk)
        if len(buf) > limit:
            raise ChunkTooLarge("Chunk size too large")


def _spool_bounded(
    reader: _ChunkReader, limit: int, name: str | None, max_memory_size: int
) -> "File[bytes]":
    """Decompress ``reader`` into a temporary file; raise :class:`ChunkTooLarge` past ``limit``.

    A request holds every chunk until all of them are stored, so decompressed
    chunks kept in memory would hold up to ``MAX_REQUEST_SIZE`` per request in
    the worker. A spooled file keeps at most ``max_memory_size`` of each chunk
    in memory, the same as uncompressed chunks, which Django already writes to
    temporary files.
    """
    spool = SpooledTemporaryFile(max_size=max_memory_size)
    size = 0
    try:
        while True:
            data = reader.read(min(DECOMPRESS_READ_SIZE, limit + 1 - size))
            if not data:
                break
            size += len(data)
            if size > limit:
                raise ChunkTooLarge("Chunk size too large")
            spool.write(data)
    except BaseException:
        spool.close()
        raise
    spool.seek(0)
    chunk = File(spool, name=name)
    chunk.size = size
    return chunk


def _decompress_bounded(
    reader: _ChunkReader, name: str | None, spool_max_memory_size: int | None
) -> "File[bytes]":
    limit = settings.SENTRY_CHUNK_UPLOAD_BLOB_SIZE
    if spool_max_memory_size is not None:
        return _spool_bounded(reader, limit, name, spool_max_memory_size)
    data = _read_bounded(reader, limit)
    chunk = File(BytesIO(data), name=name)
    chunk.size = len(data)
    return chunk


def gzip_chunk(file: UploadedFile, spool_max_memory_size: int | None) -> "File[bytes]":
    reader = GzipFile(fileobj=file, mode="rb")
    return _decompress_bounded(reader, file.name, spool_max_memory_size)


def zstd_chunk(file: UploadedFile, spool_max_memory_size: int | None) -> "File[bytes]":
    # `read_across_frames=True` mirrors the behaviour of `GzipFile.read()`
    # (which reads across concatenated gzip members) and matches the
    # convention in `src/sentry/models/eventattachment.py`. Without it a
    # multi-frame zstd payload would silently decode only the first frame
    # and produce a misleading checksum-mismatch error.
    reader = zstandard.ZstdDecompressor().stream_reader(file, read_across_frames=True)
    return _decompress_bounded(reader, file.name, spool_max_memory_size)


class ChunkUploadPermission(OrganizationArtifactPermission):
    """
    Allow OrganizationArtifactPermission OR Launchpad service authentication
    """

    # Clients read the upload options right before uploading, so write-only tokens need them.
    scope_map = {
        **OrganizationArtifactPermission.scope_map,
        "GET": [*OrganizationArtifactPermission.scope_map["GET"], "artifact:write"],
    }

    def _is_launchpad_authenticated(self, request: Request) -> bool:
        """Check if the request is authenticated via Launchpad service."""
        return isinstance(
            getattr(request, "successful_authenticator", None), LaunchpadRpcSignatureAuthentication
        )

    def has_permission(self, request: Request, view: APIView) -> bool:
        # Allow access for Launchpad service authentication
        if self._is_launchpad_authenticated(request):
            return True

        # Fall back to standard organization permission check
        return super().has_permission(request, view)

    def has_object_permission(
        self,
        request: Request,
        view: APIView,
        organization: Organization | RpcOrganization | RpcUserOrganizationContext,
    ) -> bool:
        # Allow access for Launchpad service authentication
        if self._is_launchpad_authenticated(request):
            return True

        # Fall back to standard organization permission check
        return super().has_object_permission(request, view, organization)


class ChunkUploadOptionsResponse(TypedDict):
    url: Annotated[str, ApiDescription("URL to upload chunks to")]
    chunkSize: Annotated[int, ApiDescription("Size of each chunk in bytes")]
    chunksPerRequest: Annotated[
        int, ApiDescription("Maximum number of chunks in one upload request")
    ]
    maxFileSize: Annotated[int, ApiDescription("Maximum size of an assembled file in bytes")]
    maxRequestSize: Annotated[int, ApiDescription("Maximum size of one upload request in bytes")]
    concurrency: Annotated[
        int, ApiDescription("Maximum number of upload requests to run at the same time")
    ]
    hashAlgorithm: Annotated[str, ApiDescription("Algorithm used to checksum chunks, always sha1")]
    compression: Annotated[
        list[str],
        ApiDescription(
            "Compression formats the server accepts for chunks, such as gzip and zstd. Empty when compression is off"
        ),
    ]
    accept: Annotated[
        list[str],
        ApiDescription(
            "Kinds of files the server can assemble from chunks, such as debug_files or artifact_bundles"
        ),
    ]


# Only describes the multipart body in the OpenAPI schema; the endpoint reads
# ``request.FILES`` directly.
class ChunkUploadSerializer(serializers.Serializer):
    file = serializers.ListField(
        child=serializers.FileField(),
        help_text=(
            "The chunks to upload. Name each part after the SHA-1 checksum of its uncompressed "
            "content. Repeat the field for each chunk, up to `chunksPerRequest` per request."
        ),
    )


class _ChunkUploadErrorResponse(TypedDict):
    error: str


@extend_schema(tags=["Organizations"])
@cell_silo_endpoint
class ChunkUploadEndpoint(OrganizationEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
        "POST": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    project_scope = {"GET": "org-metadata"}
    # Blobs are unique per checksum, so resending a chunk leaves the same single blob.
    idempotent_methods = frozenset({"POST"})
    owner = ApiOwner.OWNERS_INGEST

    authentication_classes = OrganizationEndpoint.authentication_classes + (
        LaunchpadRpcSignatureAuthentication,
    )

    permission_classes = (ChunkUploadPermission,)
    rate_limits = RateLimitConfig(group="CLI")

    @extend_schema(
        operation_id="getOrganizationChunkUploadOptions",
        summary="Retrieve Chunk Upload Options",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        responses={
            200: inline_sentry_response_serializer(
                "ChunkUploadOptionsResponse", ChunkUploadOptionsResponse
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[ChunkUploadOptionsResponse]:
        """
        Return the URL and limits to use when uploading file chunks, such as the chunk size,
        the number of chunks per request, and the supported compression.
        """
        endpoint = options.get("system.upload-url-prefix")
        relative_url = reverse("sentry-api-0-chunk-upload", args=[organization.slug])

        # Starting `sentry-cli@1.70.1` we added a support for relative chunk-uploads urls
        # User-Agent: sentry-cli/1.70.1
        user_agent = request.headers.get("User-Agent", "")
        sentrycli_version = SENTRYCLI_SEMVER_RE.search(user_agent)
        sentrycli_version_split = None
        if sentrycli_version is not None:
            sentrycli_version_split = (
                int(sentrycli_version.group("major")),
                int(sentrycli_version.group("minor")),
                int(sentrycli_version.group("patch")),
            )

        relative_urls_disabled = options.get("hybrid_cloud.disable_relative_upload_urls")
        requires_region_url = sentrycli_version_split and sentrycli_version_split >= (2, 30, 0)

        supports_relative_url = (
            not relative_urls_disabled
            and not requires_region_url
            and sentrycli_version_split
            and sentrycli_version_split >= (1, 70, 1)
        )

        # If user do not overwritten upload url prefix
        if len(endpoint) == 0:
            # And we support relative url uploads, return a relative, versionless endpoint (with `/api/0` stripped)
            if supports_relative_url:
                url = relative_url.lstrip(API_PREFIX)
            # Otherwise, if we do not support them, return an absolute, versioned endpoint with a default, system-wide prefix
            else:
                # We need to generate region specific upload URLs when possible to avoid hitting the API proxy
                # which tends to cause timeouts and performance issues for uploads.
                url = absolute_uri(relative_url, generate_locality_url())
        else:
            # If user overridden upload url prefix, we want an absolute, versioned endpoint, with user-configured prefix
            url = absolute_uri(relative_url, endpoint)

        compression = (
            []
            if organization.id in options.get("chunk-upload.no-compression")
            else list(CHUNK_UPLOAD_COMPRESSION)
        )
        accept = list(CHUNK_UPLOAD_ACCEPT)

        # Sentry CLI versions ≤2.39.1 require "chunkSize" to be a power of two, and will error otherwise,
        # with no way for the user to work around the error. This restriction has been removed from
        # newer Sentry CLI versions.
        # Be aware that changing "chunkSize" to something that is not a power of two will break
        # Sentry CLI ≤2.39.1.
        return Response(
            {
                "url": url,
                "chunkSize": settings.SENTRY_CHUNK_UPLOAD_BLOB_SIZE,
                "chunksPerRequest": MAX_CHUNKS_PER_REQUEST,
                "maxFileSize": MAX_FILE_SIZE,
                "maxRequestSize": MAX_REQUEST_SIZE,
                "concurrency": MAX_CONCURRENCY,
                "hashAlgorithm": HASH_ALGORITHM,
                "compression": compression,
                "accept": accept,
            }
        )

    @extend_schema(
        operation_id="uploadOrganizationChunks",
        summary="Upload File Chunks",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        request={"multipart/form-data": ChunkUploadSerializer},
        responses={
            200: RESPONSE_SUCCESS,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def post(
        self, request: Request, organization: Organization
    ) -> Response[None] | Response[_ChunkUploadErrorResponse]:
        """
        Upload file chunks so they can be assembled into debug information files or artifact
        bundles. Send requests to the URL from the chunk upload options, which uses the
        region-specific domain (for example `us.sentry.io` or `de.sentry.io`).

        Chunks may be compressed with one of the codecs listed in the options. Select it with
        the `Content-Encoding` request header. Resending a chunk is safe: chunks are stored
        by checksum, so an identical upload changes nothing.
        """
        # Create a unique instance so our logger can be decoupled from the request
        # and used in threads.
        logger = logging.getLogger("sentry.files")
        logger.info("chunkupload.start")

        encoding = request.headers.get("Content-Encoding", "").strip().lower()
        if encoding and encoding not in CHUNK_UPLOAD_COMPRESSION:
            logger.warning("chunkupload.end", extra={"status": status.HTTP_400_BAD_REQUEST})
            return Response(
                {"error": "Unsupported Content-Encoding"}, status=status.HTTP_400_BAD_REQUEST
            )

        files_plain = request.FILES.getlist("file")
        files_gzip_legacy = request.FILES.getlist("file_gzip")

        if encoding and files_gzip_legacy:
            logger.warning("chunkupload.end", extra={"status": status.HTTP_400_BAD_REQUEST})
            return Response(
                {"error": "Cannot combine Content-Encoding with file_gzip field"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate if chunks exceed the maximum chunk limit before attempting to decompress them.
        num_files = len(files_plain) + len(files_gzip_legacy)

        if num_files > MAX_CHUNKS_PER_REQUEST:
            logger.info("chunkupload.end", extra={"status": status.HTTP_400_BAD_REQUEST})
            return Response({"error": "Too many chunks"}, status=status.HTTP_400_BAD_REQUEST)

        # No files uploaded is ok
        if num_files == 0:
            logger.info("chunkupload.end", extra={"status": status.HTTP_200_OK})
            return Response(status=status.HTTP_200_OK)

        files: list[File[bytes]] = []
        try:
            return self._store_chunks(request, organization, encoding, files, logger)
        finally:
            # Decompressed chunks may be spooled to temporary files. Close them as
            # soon as the request is done instead of waiting for garbage collection.
            for file in files:
                file.close()

    def _store_chunks(
        self,
        request: Request,
        organization: Organization,
        encoding: str,
        files: "list[File[bytes]]",
        logger: logging.Logger,
    ) -> Response[None] | Response[_ChunkUploadErrorResponse]:
        checksums = []
        total_size = 0
        spool_max_memory_size = (
            options.get("chunk-upload.spool-max-memory-size")
            if options.get("chunk-upload.spool-decompressed-chunks")
            else None
        )

        try:
            for chunk, name in get_files(request, encoding, spool_max_memory_size):
                # Track the chunk before validating it, so the caller closes it
                # even when it is rejected.
                files.append(chunk)
                checksums.append(name)

                chunk_size = chunk.size
                if chunk_size > settings.SENTRY_CHUNK_UPLOAD_BLOB_SIZE:
                    logger.warning("chunkupload.end", extra={"status": status.HTTP_400_BAD_REQUEST})
                    return Response(
                        {"error": "Chunk size too large"}, status=status.HTTP_400_BAD_REQUEST
                    )

                total_size += chunk_size
                if total_size > MAX_REQUEST_SIZE:
                    logger.warning("chunkupload.end", extra={"status": status.HTTP_400_BAD_REQUEST})
                    return Response(
                        {"error": "Request too large"}, status=status.HTTP_400_BAD_REQUEST
                    )
        except ChunkTooLarge:
            logger.warning("chunkupload.end", extra={"status": status.HTTP_400_BAD_REQUEST})
            return Response({"error": "Chunk size too large"}, status=status.HTTP_400_BAD_REQUEST)
        except zstandard.ZstdError:
            logger.warning("chunkupload.end", extra={"status": status.HTTP_400_BAD_REQUEST})
            return Response({"error": "Invalid zstd payload"}, status=status.HTTP_400_BAD_REQUEST)
        except (BadGzipFile, EOFError):
            logger.warning("chunkupload.end", extra={"status": status.HTTP_400_BAD_REQUEST})
            return Response({"error": "Invalid gzip payload"}, status=status.HTTP_400_BAD_REQUEST)

        logger.info("chunkupload.post.files", extra={"len": len(files)})

        try:
            FileBlob.from_files(zip(files, checksums), organization=organization, logger=logger)
        except OSError as err:
            logger.info("chunkupload.end", extra={"status": status.HTTP_400_BAD_REQUEST})
            return Response({"error": str(err)}, status=status.HTTP_400_BAD_REQUEST)

        logger.info("chunkupload.end", extra={"status": status.HTTP_200_OK})
        return Response(status=status.HTTP_200_OK)


def get_files(
    request: Request, encoding: str, spool_max_memory_size: int | None
) -> "Iterator[tuple[File[bytes], str]]":
    for chunk in request.FILES.getlist("file"):
        if encoding == "gzip":
            yield gzip_chunk(chunk, spool_max_memory_size), chunk.name
        elif encoding == "zstd":
            yield zstd_chunk(chunk, spool_max_memory_size), chunk.name
        else:
            yield chunk, chunk.name

    # Legacy: older clients send gzipped chunks under `file_gzip` with no
    # Content-Encoding header. Prefer `Content-Encoding: gzip` on `file`.
    for chunk in request.FILES.getlist("file_gzip"):
        yield gzip_chunk(chunk, spool_max_memory_size), chunk.name
