import base64
import uuid
import zipfile
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Annotated, Protocol, TypedDict, cast

from django.contrib.auth.models import AnonymousUser

from sentry.api.serializers import Serializer
from sentry.apidocs.descriptions import ApiDescription
from sentry.models.artifactbundle import (
    ArtifactBundleArchive,
    ReleaseArtifactBundle,
    SourceFileType,
)
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser

INVALID_SOURCE_FILE_TYPE = 0

type ArtifactBundleRow = tuple[int, uuid.UUID, int, datetime | None, datetime]


class ArtifactBundleAssociationResponse(TypedDict):
    release: Annotated[str | None, ApiDescription("Version of the release the bundle belongs to")]
    dist: Annotated[
        str | None, ApiDescription("Name of the distribution the bundle belongs to, if any")
    ]


class ArtifactBundlesSerializerResponse(TypedDict):
    bundleId: Annotated[str, ApiDescription("ID of the artifact bundle (a UUID)")]
    associations: Annotated[
        list[ArtifactBundleAssociationResponse],
        ApiDescription("Releases and distributions the bundle is associated with, newest first"),
    ]
    fileCount: Annotated[int, ApiDescription("Number of files in the bundle")]
    dateModified: Annotated[
        str | None, ApiDescription("When the bundle was last modified (ISO 8601)")
    ]
    date: Annotated[str | None, ApiDescription("When the bundle was uploaded (ISO 8601)")]


class ArtifactBundleFilesSerializerResponse(TypedDict):
    id: Annotated[
        str,
        ApiDescription(
            "ID of the file: its path inside the bundle, base64url-encoded. Use it to download the file"
        ),
    ]
    fileType: Annotated[
        int,
        ApiDescription(
            "Type of the file: 1 source, 2 minified source, 3 source map, 4 indexed RAM bundle, 0 unknown"
        ),
    ]
    filePath: Annotated[str | None, ApiDescription("URL of the file, such as `~/static/app.js`")]
    fileSize: Annotated[int | None, ApiDescription("Size of the file in bytes")]
    debugId: Annotated[str | None, ApiDescription("Debug ID of the file, if it has one")]
    sourcemap: Annotated[
        str | None, ApiDescription("Value of the file's `Sourcemap` header, if it has one")
    ]


class ArtifactBundleFilesResponse(ArtifactBundlesSerializerResponse):
    files: Annotated[
        list[ArtifactBundleFilesSerializerResponse],
        ApiDescription("Files in the bundle that match the query, sorted by path"),
    ]


class ArtifactBundleFile(Protocol):
    file_path: str
    info: Mapping[str, object]


class ArtifactBundleFileAttrs(TypedDict):
    file_type: SourceFileType | None
    file_path: str
    file_url: str | None
    file_info: zipfile.ZipInfo | None
    debug_id: str | None
    sourcemap: str | None


class ArtifactBundlesSerializer(Serializer[ArtifactBundlesSerializerResponse]):
    @staticmethod
    def _compute_associations(
        item: ArtifactBundleRow, grouped_bundles: dict[int, list[tuple[str, str]]]
    ) -> list[ArtifactBundleAssociationResponse]:
        associations: list[ArtifactBundleAssociationResponse] = []

        grouped_bundle = grouped_bundles.get(item[0], [])
        # We preserve the order of the list inside the grouped bundle.
        for release, dist in grouped_bundle:
            associations.append({"release": release or None, "dist": dist or None})

        return associations

    @staticmethod
    def _format_date(date: datetime | None) -> str | None:
        return None if date is None else date.isoformat()[:19] + "Z"

    def get_attrs(
        self,
        item_list: Sequence[ArtifactBundleRow],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> dict[ArtifactBundleRow, dict[str, object]]:
        # We sort by id, since it's the best (already existing) field to define total order of
        # release associations that is somehow consistent with upload sequence.
        release_artifact_bundles = ReleaseArtifactBundle.objects.filter(
            artifact_bundle_id__in=[r[0] for r in item_list]
        ).order_by("-id")

        grouped_bundles: dict[int, list[tuple[str, str]]] = {}
        for release in release_artifact_bundles:
            bundles = grouped_bundles.setdefault(release.artifact_bundle_id, [])
            bundles.append((release.release_name, release.dist_name))

        return {
            item: {
                "bundle_id": item[1],
                "associations": self._compute_associations(item, grouped_bundles),
                "file_count": item[2],
                "date_last_modified": item[3],
                "date_uploaded": item[4],
            }
            for item in item_list
        }

    def serialize(
        self,
        obj: ArtifactBundleRow,
        attrs: Mapping[str, object],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> ArtifactBundlesSerializerResponse:
        return {
            "bundleId": str(attrs["bundle_id"]),
            "associations": cast("list[ArtifactBundleAssociationResponse]", attrs["associations"]),
            "fileCount": cast(int, attrs["file_count"]),
            "dateModified": self._format_date(cast("datetime | None", attrs["date_last_modified"])),
            "date": self._format_date(cast("datetime | None", attrs["date_uploaded"])),
        }


class ArtifactBundleFilesSerializer(Serializer[ArtifactBundleFilesSerializerResponse]):
    def __init__(self, archive: ArtifactBundleArchive, *args: object, **kwargs: object) -> None:
        Serializer.__init__(self, *args, **kwargs)
        self.archive = archive

    def get_attrs(
        self,
        item_list: Sequence[ArtifactBundleFile],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> dict[ArtifactBundleFile, ArtifactBundleFileAttrs]:
        return {item: self._compute_attrs(item) for item in item_list}

    def _compute_attrs(self, item: ArtifactBundleFile) -> ArtifactBundleFileAttrs:
        file_path = item.file_path
        info = item.info

        headers = self.archive.normalize_headers(cast("dict[str, object]", info.get("headers", {})))
        debug_id = self.archive.normalize_debug_id(headers.get("debug-id"))
        sourcemap = cast("str | None", headers.get("sourcemap"))

        return {
            "file_type": SourceFileType.from_lowercase_key(cast("str | None", info.get("type"))),
            "file_path": file_path,
            "file_url": self.archive.get_file_url_by_file_path(file_path),
            "file_info": self.archive.get_file_info(file_path),
            "debug_id": debug_id,
            "sourcemap": sourcemap,
        }

    def serialize(
        self,
        obj: ArtifactBundleFile,
        attrs: Mapping[str, object],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> ArtifactBundleFilesSerializerResponse:
        file_attrs = cast(ArtifactBundleFileAttrs, attrs)
        return {
            "id": base64.urlsafe_b64encode(file_attrs["file_path"].encode()).decode(),
            # In case the file type string was invalid, we return the sentinel value INVALID_SOURCE_FILE_TYPE.
            "fileType": (
                file_attrs["file_type"].value
                if file_attrs["file_type"] is not None
                else INVALID_SOURCE_FILE_TYPE
            ),
            # We decided to return the file url as file path for better searchability.
            "filePath": file_attrs["file_url"],
            "fileSize": (
                file_attrs["file_info"].file_size if file_attrs["file_info"] is not None else None
            ),
            "debugId": file_attrs["debug_id"],
            "sourcemap": file_attrs["sourcemap"],
        }
