from __future__ import annotations

import enum
import errno
import hashlib
import logging
import os
import os.path
import re
import shutil
import tempfile
import uuid
import zipfile
from collections.abc import Callable, Container, Iterable, Mapping
from datetime import datetime
from typing import (
    IO,
    TYPE_CHECKING,
    Any,
    ClassVar,
    cast,
    overload,
)

from django.conf import settings
from django.db import models
from django.db.models import ProtectedError, Q
from django.db.models.functions import Now
from django.http import HttpRequest
from django.utils import timezone
from symbolic.debuginfo import (
    Archive,
    BcSymbolMap,
    Object,
    UuidMapping,
    normalize_code_id,
    normalize_debug_id,
)
from symbolic.exceptions import ObjectErrorUnsupportedObject, SymbolicError

from sentry import features, options
from sentry.backup.scopes import RelocationScope
from sentry.constants import KNOWN_DIF_FORMATS
from sentry.db.models import (
    BoundedBigIntegerField,
    FlexibleForeignKey,
    Model,
    cell_silo_model,
    sane_repr,
)
from sentry.db.models.fields.jsonfield import LegacyTextJSONField
from sentry.db.models.manager.base import BaseManager
from sentry.models.files.file import File
from sentry.models.files.utils import clear_cached_files
from sentry.objectstore import UsecaseId, get_download_redirect_url, get_session
from sentry.objectstore.metrics import measure_storage_operation
from sentry.utils import json, metrics
from sentry.utils.retries import ConditionalRetryPolicy
from sentry.utils.zip import safe_extract_zip

if TYPE_CHECKING:
    from objectstore_client import Session

    from sentry.models.project import Project

logger = logging.getLogger(__name__)

DIF_MIMETYPES = {v: k for k, v in KNOWN_DIF_FORMATS.items()}

_proguard_file_re = re.compile(r"/proguard/(?:mapping-)?(.*?)\.txt$")

_DXIL_HEADER = b"DXBC"
_SHADER_CODE_ID_RE = re.compile(r"^[0-9a-f]{16}$")


def normalize_shader_code_id(code_id: str | None) -> str | None:
    """The `code_id` of a `dxil` file in lower case, or None unless it is 16 hex characters."""
    if code_id is None:
        return None
    code_id = code_id.lower()
    return code_id if _SHADER_CODE_ID_RE.match(code_id) else None


SHADER_GROUP_MAX_LENGTH = 512


def _dif_file_extension(file_format: str, file_type: str | None) -> str:
    if file_format == "breakpad":
        return ".sym"
    if file_format == "macho":
        return ".debug" if file_type == "dbg" else ""
    if file_format == "proguard":
        return ".txt"
    if file_format == "elf":
        return "" if file_type == "exe" else ".debug"
    if file_format == "pe":
        return ".exe" if file_type == "exe" else ".dll"
    if file_format == "pdb" or file_format == "portablepdb":
        return ".pdb"
    if file_format == "sourcebundle":
        return ".src.zip"
    if file_format == "wasm":
        return ".wasm"
    if file_format == "bcsymbolmap":
        return ".bcsymbolmap"
    if file_format == "uuidmap":
        return ".plist"
    if file_format == "il2cpp":
        return ".json"
    if file_format == "dartsymbolmap":
        return ".json"
    if file_format == "dxil":
        return ".dxil"
    if file_format == "wasmsourcemap":
        return ".wasm.map"

    return ""


@overload
def _normalize_code_id(code_id: None) -> None: ...
@overload
def _normalize_code_id(code_id: str) -> str: ...
def _normalize_code_id(code_id: str | None) -> str | None:
    normalize = cast("Callable[[str | None], str | None]", normalize_code_id)
    return normalize(code_id)


def wasm_legacy_code_id(code_id: str) -> str | None:
    """For a 32-character debug ID, computes the "legacy" code ID by
    prepending `"10"`.

    32 characters is the length of the unhyphenated representation of
    a UUID. The "legacy" code ID is how any `symbolic` version before
    14.0.0a4 would have read the code ID of a WASM file.
    See INGEST-1282 and https://github.com/getsentry/symbolic/pull/1093.
    """
    if len(code_id) != 32:
        return None
    try:
        return _normalize_code_id(f"10{code_id}")
    except SymbolicError:
        return None


def wasm_legacy_debug_id(debug_id: str) -> str | None:
    """For a 36-character debug ID, computes the "legacy" debug ID by
    discarding the last two characters and prepending `"10"`.

    36 characters is the length of the hyphenated representation of
    a UUID. The "legacy" debug ID is how any `symbolic` version before
    14.0.0a4 would have read the debug ID of a WASM file.
    See INGEST-1282 and https://github.com/getsentry/symbolic/pull/1093.
    """
    if len(debug_id) != 36:
        return None
    try:
        return normalize_debug_id(f"10{_normalize_code_id(debug_id)[:-2]}")
    except SymbolicError:
        return None


class BadDif(Exception):
    pass


class ProjectDebugFileManager(BaseManager["ProjectDebugFile"]):
    def find_missing(self, checksums: Iterable[str], project: Project) -> list[str]:
        if not checksums:
            return []

        checksums = [x.lower() for x in checksums]
        missing = set(checksums)

        found = ProjectDebugFile.objects.filter(
            checksum__in=checksums, project_id=project.id
        ).values_list("checksum", flat=True)

        missing.difference_update(checksum for checksum in found if checksum is not None)

        return sorted(missing)

    def find_by_debug_ids(
        self, project: Project, debug_ids: Container[str], features: Iterable[str] | None = None
    ) -> dict[str, ProjectDebugFile]:
        """Finds debug information files matching the given debug identifiers.

        If a set of features is specified, only files that satisfy all features
        will be returned. This does not apply to legacy debug files that were
        not tagged with features.

        Returns a dict of debug files keyed by their debug identifier.
        """
        features = frozenset(features) if features is not None else frozenset()

        query = Q(project_id=project.id, debug_id__in=debug_ids)
        difs = list(ProjectDebugFile.objects.filter(query).select_related("file").order_by("-id"))

        # because otherwise this would be a circular import:
        from sentry.debug_files.debug_files import maybe_renew_debug_files

        maybe_renew_debug_files(difs)

        difs_by_id: dict[str, list[ProjectDebugFile]] = {}
        for dif in difs:
            difs_by_id.setdefault(dif.debug_id, []).append(dif)

        rv = {}
        for debug_id, group in difs_by_id.items():
            with_features = [dif for dif in group if "features" in (dif.data or ())]

            # In case we've never computed features for any of these files, we
            # just take the first one and assume that it matches.
            if not with_features:
                rv[debug_id] = group[0]
                continue

            # There's at least one file with computed features. Older files are
            # considered redundant and will be deleted. We search for the first
            # file matching the given feature set. This might not resolve if no
            # DIF matches the given feature set.
            for dif in with_features:
                if dif.features >= features:
                    rv[debug_id] = dif
                    break

        return rv


@cell_silo_model
class ProjectDebugFile(Model):
    __relocation_scope__ = RelocationScope.Excluded

    # When the migration to Objectstore is complete, this can be removed.
    file = FlexibleForeignKey("sentry.File", null=True, on_delete=models.PROTECT)
    checksum = models.CharField(max_length=40, null=True, db_index=True)
    object_name = models.TextField()
    cpu_name = models.CharField(max_length=40)
    project_id = BoundedBigIntegerField(null=True, db_index=True)
    debug_id = models.CharField(max_length=64, db_column="uuid")
    code_id = models.CharField(max_length=64, null=True)
    data = LegacyTextJSONField(default=dict, null=True)
    date_accessed = models.DateTimeField(default=timezone.now, db_default=Now())

    # (INGEST-1282) These columns exists to store the "legacy" (incorrect)
    # code ID and debug ID for WASM files. We need to store them for lookup purposes.
    wasm_legacy_code_id = models.CharField(max_length=64, null=True)
    wasm_legacy_debug_id = models.CharField(max_length=64, null=True)

    # The following fields are present if and only if the file is stored in Objectstore.
    # Key of the file in Objectstore.
    storage_path = models.TextField(null=True)
    # Mirrors `file.headers["Content-Type"]` for files stored in Objectstore.
    content_type = models.TextField(null=True)
    # Mirrors `file.size` for files stored in Objectstore.
    file_size = BoundedBigIntegerField(null=True)
    # Mirrors `file.timestamp` for files stored in Objectstore.
    date_created = models.DateTimeField(null=True)

    objects: ClassVar[ProjectDebugFileManager] = ProjectDebugFileManager()

    difcache: ClassVar[DIFCache]

    class Meta:
        indexes = (
            models.Index(fields=("project_id", "debug_id")),
            models.Index(fields=("project_id", "code_id")),
            models.Index(fields=("project_id", "wasm_legacy_debug_id")),
            models.Index(fields=("project_id", "wasm_legacy_code_id")),
        )
        db_table = "sentry_projectdsymfile"
        app_label = "sentry"

    __repr__ = sane_repr("object_name", "cpu_name", "debug_id")

    def uses_objectstore_for_read(self) -> bool:
        return self.storage_path is not None

    def get_checksum(self) -> str:
        if self.uses_objectstore_for_read():
            assert self.checksum is not None
            return self.checksum
        if self.file is not None:
            assert self.file.checksum is not None
            return self.file.checksum
        raise ValueError("ProjectDebugFile has neither file nor storage_path")

    def get_content_type(self) -> str:
        if self.uses_objectstore_for_read():
            assert self.content_type is not None
            return str(self.content_type)
        if self.file is not None:
            content_type = self.file.headers.get("Content-Type", "unknown")
            return content_type
        raise ValueError("ProjectDebugFile has neither file nor storage_path")

    def get_file_size(self) -> int:
        if self.uses_objectstore_for_read():
            assert self.file_size is not None
            return int(self.file_size)
        if self.file is not None:
            assert self.file.size is not None
            return self.file.size
        raise ValueError("ProjectDebugFile has neither file nor storage_path")

    def get_date_created(self) -> datetime:
        if self.uses_objectstore_for_read():
            assert self.date_created is not None
            return self.date_created
        if self.file is not None:
            return self.file.timestamp
        raise ValueError("ProjectDebugFile has neither file nor storage_path")

    @property
    def file_format(self) -> str:
        ct = self.get_content_type().lower()
        return KNOWN_DIF_FORMATS.get(ct, "unknown")

    @property
    def file_type(self) -> str | None:
        if self.data:
            val: Any | None = self.data.get("type")
            if isinstance(val, str) or val is None:
                return val
            else:
                logger.error("Incorrect type stored for file_type: %r", val)
                return None
        else:
            return None

    @property
    def file_extension(self) -> str:
        return _dif_file_extension(self.file_format, self.file_type)

    @property
    def features(self) -> frozenset[str]:
        return frozenset((self.data or {}).get("features", []))

    def get_objectstore_session(self) -> Session:
        from sentry.models.project import Project

        try:
            project = Project.objects.get_from_cache(id=self.project_id)
            return get_session(UsecaseId.DEBUG_FILES, project)
        except Project.DoesNotExist:
            logger.exception("Project doesn't exist, probably deleted")
            raise

    def get_file(self) -> IO[bytes]:
        """Returns the underlying contents as a file-like object. The caller is responsible for closing it."""

        if self.uses_objectstore_for_read():
            assert self.storage_path is not None
            try:
                response = self.get_objectstore_session().get(self.storage_path)
                if response is None:
                    raise FileNotFoundError("Debug file does not exist in objectstore")
                return response.payload
            except Exception:
                logger.exception("Failed to read debug file from Objectstore")
                raise
        if self.file is not None:
            with measure_storage_operation("get", "debug_files", self.get_file_size()):
                return self.file.getfile()
        raise ValueError("ProjectDebugFile has neither file nor storage_path")

    def get_objectstore_presigned_url(self, request: HttpRequest) -> str:
        """
        Returns the URL that `request` should be redirected to in order to download this debug file
        directly from Objectstore.

        This function should only be called if this debug file is Objectstore-backed, it will raise an exception otherwise.
        """
        from sentry.models.project import Project

        if self.storage_path is None:
            raise ValueError("debug file is not stored in Objectstore")

        session = self.get_objectstore_session()
        org_id = Project.objects.get_from_cache(id=self.project_id).organization_id
        return get_download_redirect_url(
            request,
            session,
            org_id,
            self.storage_path,
            presigned=options.get("objectstore.presigned-urls"),
        )

    def save_to(self, path: str) -> None:
        if self.uses_objectstore_for_read():
            assert self.storage_path is not None
            path = os.path.abspath(path)
            base = os.path.dirname(path)
            os.makedirs(base, exist_ok=True)

            tmp = None
            tmp_path = None
            try:
                # Get the payload and save it to a temporary file.
                response = self.get_objectstore_session().get(self.storage_path)
                if response is None:
                    raise FileNotFoundError("Debug file does not exist in objectstore")
                stream = response.payload
                try:
                    tmp = tempfile.NamedTemporaryFile(dir=base, delete=False)
                    tmp_path = tmp.name
                    shutil.copyfileobj(stream, tmp)
                    tmp.flush()
                    tmp.close()
                    tmp = None
                finally:
                    stream.close()

                if not os.path.exists(path):
                    os.rename(tmp_path, path)
                else:
                    # Someone else has already materialized this cached file.
                    # Keep the previous one, clean up our temporary one.
                    os.remove(tmp_path)
                tmp_path = None
            finally:
                if tmp is not None:
                    tmp.close()
                if tmp_path is not None:
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass
        elif self.file is not None:
            self.file.save_to(path)
        else:
            raise ValueError("ProjectDebugFile has neither file nor storage_path")

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        ret = super().delete(*args, **kwargs)

        # Retention cleanup leaves the object to expire. Explicit deletions remove it.
        if self.storage_path is not None and not os.environ.get("_SENTRY_CLEANUP"):
            # Objectstore-backed files cannot be referenced by multiple debug file rows.
            try:
                self.get_objectstore_session().delete(self.storage_path)
            except Exception:
                logger.exception("Failed to delete ProjectDebugFile, will be cleaned up by TTI")
        if self.file is not None:
            # If another debug file row still references this File, keep the File.
            # Concurrent last-reference deletes can still leave an unreferenced File
            # row behind, but no surviving ProjectDebugFile should point to a deleted
            # File.
            try:
                self.file.delete()
            except ProtectedError:
                pass

        return ret


def clean_redundant_difs(project: Project, debug_id: str) -> None:
    """Deletes redundant debug files from the database and file storage. A debug
    file is considered redundant if there is a newer file with the same debug
    identifier and the same or a superset of its features.
    """
    difs = (
        ProjectDebugFile.objects.filter(project_id=project.id, debug_id=debug_id)
        .select_related("file")
        .order_by("-id")
    )

    all_features: set[str] = set()
    bcsymbolmap_seen = False
    uuidmap_seen = False
    il2cpp_seen = False
    dxil_seen = False
    wasmsourcemap_seen = False
    # Whether a file has been kept by the generic rule below. The companion files above share the
    # debug id but never add to `all_features`, so they must not count as a newer file there.
    generic_seen = False
    for dif in difs:
        mime_type = dif.get_content_type()
        if mime_type == DIF_MIMETYPES["bcsymbolmap"]:
            if not bcsymbolmap_seen:
                bcsymbolmap_seen = True
            else:
                dif.delete()
        elif mime_type == DIF_MIMETYPES["uuidmap"]:
            if not uuidmap_seen:
                uuidmap_seen = True
            else:
                dif.delete()
        elif mime_type == DIF_MIMETYPES["il2cpp"]:
            if not il2cpp_seen:
                il2cpp_seen = True
            else:
                dif.delete()
        elif mime_type == DIF_MIMETYPES["dxil"]:
            if not dxil_seen:
                dxil_seen = True
            else:
                dif.delete()
        elif mime_type == DIF_MIMETYPES["wasmsourcemap"]:
            if not wasmsourcemap_seen:
                wasmsourcemap_seen = True
            else:
                dif.delete()
        else:
            # We always keep the latest file. If it has no features, likely the
            # previous files did not have features either and will be removed, or we
            # keep both. Subsequent uploads will remove this file later.
            if generic_seen and dif.features <= all_features:
                dif.delete()
            else:
                generic_seen = True
                all_features.update(dif.features)


def detect_single_dif_from_path(
    path: str,
    name: str | None = None,
    debug_id: str | None = None,
    code_id: str | None = None,
    shader_group: str | None = None,
) -> DifMeta:
    """Like :func:`detect_dif_from_path`, but requires exactly one architecture."""
    result = detect_dif_from_path(
        path, name=name, debug_id=debug_id, code_id=code_id, shader_group=shader_group
    )

    if len(result) != 1:
        raise BadDif("Object contains %s architectures (1 expected)" % len(result))

    return result[0]


def _get_dif_object_name(meta: DifMeta) -> str:
    if meta.file_format == "proguard":
        return "proguard-mapping"
    if meta.file_format in (
        "macho",
        "elf",
        "pdb",
        "pe",
        "portablepdb",
        "wasm",
        "sourcebundle",
        "bcsymbolmap",
        "uuidmap",
        "il2cpp",
        "dartsymbolmap",
        "dxil",
        "wasmsourcemap",
    ):
        return meta.name
    if meta.file_format == "breakpad":
        return meta.name[:-4] if meta.name.endswith(".sym") else meta.name
    raise TypeError(f"unknown dif type {meta.file_format!r}")


def get_dif_download_filename(meta: DifMeta) -> str:
    file_type = (meta.data or {}).get("type")
    return f"{os.path.basename(meta.debug_id)}{_dif_file_extension(meta.file_format, file_type)}"


def find_existing_dif(project: Project, meta: DifMeta, checksum: str) -> ProjectDebugFile | None:
    return (
        ProjectDebugFile.objects.select_related("file")
        .filter(
            project_id=project.id, debug_id=meta.debug_id, checksum=checksum, data__isnull=False
        )
        .order_by("-id")
        .first()
    )


def _get_fileobj_checksum_and_size(fileobj: IO[bytes]) -> tuple[str, int]:
    file_size = 0
    hasher = hashlib.sha1()
    while True:
        chunk = fileobj.read(16384)
        if not chunk:
            break
        hasher.update(chunk)
        file_size += len(chunk)
    fileobj.seek(0)
    return hasher.hexdigest(), file_size


def create_dif_from_file(
    project: Project,
    meta: DifMeta,
    file: File,
) -> tuple[ProjectDebugFile, bool]:
    """Creates a legacy-backed ``ProjectDebugFile`` from an existing ``File``.

    Use this when the DIF has already been written to Sentry's legacy ``File`` storage. The
    existing ``File`` is retained. To create an Objectstore-only DIF from a file-like object, use
    ``create_dif_from_fileobj`` instead.
    """
    file_size = file.size
    assert file_size is not None
    checksum = file.checksum
    assert checksum is not None

    dif = find_existing_dif(project, meta, checksum)

    if dif is not None:
        return dif, False

    object_name = _get_dif_object_name(meta)
    content_type = DIF_MIMETYPES[meta.file_format]

    file.type = "project.dif"
    file.headers["Content-Type"] = content_type
    file.save()

    metrics.distribution(
        "storage.put.size",
        file_size,
        tags={"usecase": "debug_files", "compression": "none"},
        unit="byte",
    )

    dif = ProjectDebugFile.objects.create(
        file=file,
        checksum=checksum,
        debug_id=meta.debug_id,
        code_id=meta.code_id,
        wasm_legacy_code_id=meta.legacy_code_id,
        wasm_legacy_debug_id=meta.legacy_debug_id,
        cpu_name=meta.arch,
        object_name=object_name,
        project_id=project.id,
        data=meta.data,
    )

    # The DIF we've just created might actually be removed here again. But since
    # this can happen at any time in near or distant future, we don't care and
    # assume a successful upload. The DIF will be reported to the uploader and
    # reprocessing can start.
    clean_redundant_difs(project, meta.debug_id)

    return dif, True


def create_dif_from_fileobj(
    project: Project, meta: DifMeta, fileobj: IO[bytes]
) -> tuple[ProjectDebugFile, bool]:
    """Creates an Objectstore-backed ``ProjectDebugFile`` from a file-like object.

    Use this when the DIF content is available in a readable file object and should be stored
    only in Objectstore. To create a DIF from an existing legacy ``File``, use
    ``create_dif_from_file`` instead. This function intentionally does not check feature flags:
    callers must only use it when exclusive Objectstore writes are enabled. Objectstore upload
    failures are fatal.
    """
    checksum, file_size = _get_fileobj_checksum_and_size(fileobj)

    dif = find_existing_dif(project, meta, checksum)

    if dif is not None:
        return dif, False

    object_name = _get_dif_object_name(meta)
    content_type = DIF_MIMETYPES[meta.file_format]
    session = get_session(UsecaseId.DEBUG_FILES, project)
    storage_path: str | None = None

    def upload() -> str:
        fileobj.seek(0)
        return session.put(
            fileobj,
            content_type=content_type,
            filename=get_dif_download_filename(meta),
        )

    try:
        storage_path = ConditionalRetryPolicy(
            test_function=lambda attempt_number, _: attempt_number <= 2,
            delay_function=lambda attempt_number: 3**attempt_number,
        )(upload)
    except Exception:
        logger.exception("Failed to write debug file to Objectstore")
        raise

    objectstore_metadata = {
        "storage_path": storage_path,
        "content_type": content_type,
        "file_size": file_size,
        "date_created": timezone.now(),
    }

    try:
        dif = ProjectDebugFile.objects.create(
            file=None,
            checksum=checksum,
            debug_id=meta.debug_id,
            code_id=meta.code_id,
            wasm_legacy_code_id=meta.legacy_code_id,
            wasm_legacy_debug_id=meta.legacy_debug_id,
            cpu_name=meta.arch,
            object_name=object_name,
            project_id=project.id,
            data=meta.data,
            **objectstore_metadata,
        )
    except Exception:
        if storage_path is not None:
            assert session is not None
            try:
                session.delete(storage_path)
            except Exception:
                logger.exception("Failed to clean up Objectstore debug file after database error")
        raise

    # The DIF we've just created might actually be removed here again. But since
    # this can happen at any time in near or distant future, we don't care and
    # assume a successful upload. The DIF will be reported to the uploader and
    # reprocessing can start.
    clean_redundant_difs(project, meta.debug_id)

    return dif, True


def _analyze_progard_filename(filename: str | None) -> str | None:
    if filename is None:
        return None

    match = _proguard_file_re.search(filename)
    if match is None:
        return None

    ident = match.group(1)

    try:
        return str(uuid.UUID(ident))
    except Exception:
        return None


def get_debug_id_from_dif_request(name: str | None, debug_id: str | None) -> str | None:
    """Returns the effective debug ID from assemble request metadata.

    Most DIF uploads provide an explicit ``debug_id``. ProGuard mappings instead
    encode it in the request ``name`` such as ``/proguard/mapping-<uuid>.txt``.
    """
    try:
        normalized_id = normalize_debug_id(debug_id)
    except SymbolicError:
        normalized_id = None

    return normalized_id or _analyze_progard_filename(name)


def build_proguard_reupload_dif_meta(source_dif: ProjectDebugFile, debug_id: str) -> DifMeta:
    """Builds trusted ProGuard metadata for cloning a row with a new debug ID."""
    return DifMeta(
        file_format="proguard",
        arch=source_dif.cpu_name,
        debug_id=debug_id,
        code_id=source_dif.code_id,
        path=source_dif.object_name,
        name=source_dif.object_name,
        data=source_dif.data,
    )


@cell_silo_model
class ProguardArtifactRelease(Model):
    __relocation_scope__ = RelocationScope.Excluded

    organization_id = BoundedBigIntegerField()
    project_id = BoundedBigIntegerField()
    release_name = models.CharField(max_length=250)
    proguard_uuid = models.UUIDField(db_index=True)
    project_debug_file = FlexibleForeignKey("sentry.ProjectDebugFile")
    date_added = models.DateTimeField(default=timezone.now)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_proguardartifactrelease"

        unique_together = (("project_id", "release_name", "proguard_uuid"),)


class DifMeta:
    def __init__(
        self,
        file_format: str,
        arch: str,
        debug_id: str,
        path: str,
        code_id: str | None = None,
        legacy_code_id: str | None = None,
        legacy_debug_id: str | None = None,
        name: str | None = None,
        data: Any | None = None,
    ):
        self.file_format = file_format
        self.arch = arch
        self.debug_id = debug_id  # TODO(flub): should this use normalize_debug_id()?
        self.code_id = code_id
        self.legacy_code_id = legacy_code_id
        self.legacy_debug_id = legacy_debug_id
        self.path = path
        self.data = data

        if name is not None:
            self.name = os.path.basename(name)
        elif path is not None:
            self.name = os.path.basename(path)

    @classmethod
    def from_object(
        cls,
        obj: Object,
        path: str,
        name: str | None = None,
        debug_id: str | None = None,
    ) -> DifMeta:
        if debug_id is not None:
            try:
                debug_id = normalize_debug_id(debug_id)
            except SymbolicError:
                debug_id = None

        # Only allow overrides in the debug_id's age if the rest of the debug id
        # matches with what we determine from the object file. We generally
        # trust the server more than the client.
        obj_id = obj.debug_id
        if obj_id and debug_id and obj_id[:36] == debug_id[:36]:
            obj_id = debug_id

        legacy_code_id = None
        legacy_debug_id = None
        if obj.file_format == "wasm" and obj.code_id and len(obj.code_id) == 32:
            # (INGEST-1282) For WASM files, the "legacy" code ID is the actual
            # code ID with its length prepended as a varuint32. In the common
            # case that the code ID is a UUID, that means that the legacy code
            # ID has an additional `0x10` byte at the front.
            #
            # Since for WASM files the debug ID is always the first 16 bytes of the
            # code ID, in return for the additional byte at the front one byte gets
            # dropped from the back.
            #
            # We recompute these legacy IDs here and write them into special fields
            # in the `DifMeta` (and later, the `ProjectDebugFile` model).
            # We only do this if the code ID is 16B long, because I haven't actually
            # seen anything other than a UUID as the build ID and generalizing this
            # would complicate the code quite a bit.
            #
            # These "legacy" IDs exist because of a longstanding bug in WASM build ID
            # parsing that was fixed in https://github.com/getsentry/symbolic/pull/1093.
            legacy_code_id = wasm_legacy_code_id(obj.code_id)
            legacy_debug_id = wasm_legacy_debug_id(obj.debug_id)

        return cls(
            file_format=obj.file_format,
            arch=obj.arch,
            debug_id=obj_id,
            code_id=obj.code_id,
            legacy_code_id=legacy_code_id,
            legacy_debug_id=legacy_debug_id,
            path=path,
            # TODO: Extract the object name from the object
            name=name,
            data={"type": obj.kind, "features": list(obj.features)},
        )

    @property
    def basename(self) -> str:
        return os.path.basename(self.path)


class DifKind(enum.Enum):
    """The different kind of DIF files we can handle."""

    Object = enum.auto()
    BcSymbolMap = enum.auto()
    UuidMap = enum.auto()
    # A JSON object: an il2cpp line mapping or a WASM source map. They can only be told apart
    # once the JSON is parsed, see `detect_dif_from_path`.
    JsonObject = enum.auto()
    DartSymbolMap = enum.auto()
    Dxil = enum.auto()
    # TODO(flub): should we include proguard?  The tradeoff is that we'd be matching the
    # regex of it twice.  That cost is probably not too great to worry about.


def _load_json(path: str) -> Any:
    try:
        with open(path, "rb") as fp:
            return json.load(fp)
    # ValueError covers JSONDecodeError and invalid UTF-8; deep nesting raises RecursionError.
    except (ValueError, RecursionError) as e:
        logger.debug("File failed to load as JSON: %s", path)
        raise BadDif("Invalid JSON: %s" % e)


def _is_source_map(data: Any) -> bool:
    """Whether a parsed JSON document looks like a source map (any version)."""
    return (
        isinstance(data, dict) and "version" in data and ("mappings" in data or "sections" in data)
    )


def _try_normalize_debug_id(debug_id: str) -> str | None:
    try:
        return normalize_debug_id(debug_id)
    except SymbolicError:
        return None


def _wasm_source_map_debug_id(data: dict[str, Any], debug_id: str | None) -> str:
    """The normalized debug id to store a WASM source map under.

    A map can carry its own id in `debugId` (the source map debug id proposal, which Emscripten
    fills with the module's build id) or in the legacy `debug_id`. That id wins over the one the
    client sends. Without either, the client must send the module's build id.
    """
    embedded = data.get("debugId")
    if embedded is None:
        embedded = data.get("debug_id")

    if embedded is None:
        if debug_id is None:
            raise BadDif("Missing debug_id for wasmsourcemap")
        try:
            return normalize_debug_id(debug_id)
        except SymbolicError as e:
            raise BadDif("Invalid debug_id for wasmsourcemap: %s" % e)

    if not isinstance(embedded, str):
        raise BadDif("Invalid debugId in wasmsourcemap: %r" % embedded)
    try:
        embedded = normalize_debug_id(embedded)
    except SymbolicError as e:
        raise BadDif("Invalid debugId in wasmsourcemap: %s" % e)

    if debug_id is not None and _try_normalize_debug_id(debug_id) != embedded:
        # Symbolicator looks up the map by the module's build id. A map stamped with another id is
        # stored under its own id, so it is never paired with the module it was uploaded next to.
        logger.warning(
            "wasmsourcemap.debug_id_mismatch",
            extra={"embedded_debug_id": embedded, "debug_id": debug_id},
        )
    return embedded


def _detect_wasm_source_map(
    data: dict[str, Any], path: str, name: str | None, debug_id: str | None
) -> list[DifMeta]:
    if data["version"] != 3:
        raise BadDif("Unsupported source map version: %r" % data["version"])
    if "sections" in data:
        raise BadDif("Index source maps are not supported")
    # Without a debug_id from the client (files inside a zip upload), only the name tells a WASM
    # map from a JS one: both can carry a `debugId`, and JS maps are not debug files.
    if debug_id is None and not (name or os.path.basename(path)).endswith(".wasm.map"):
        raise BadDif("Missing debug_id for a source map not named <module>.wasm.map")
    debug_id = _wasm_source_map_debug_id(data, debug_id)
    logger.debug("File loaded as wasmsourcemap: %s", path)
    return [
        DifMeta(
            file_format="wasmsourcemap",
            arch="any",
            debug_id=debug_id,
            legacy_debug_id=wasm_legacy_debug_id(debug_id),
            name=name,
            path=path,
            data={"features": []},
        )
    ]


def _detect_il2cpp(path: str, name: str | None, debug_id: str | None) -> list[DifMeta]:
    if debug_id is None:
        raise BadDif("Missing debug_id for il2cpp")
    logger.debug("File loaded as il2cpp: %s", path)
    return [DifMeta(file_format="il2cpp", arch="any", debug_id=debug_id, name=name, path=path)]


def determine_dif_kind(path: str) -> DifKind:
    """Returns the :class:`DifKind` detected at `path`."""
    # TODO(flub): Using just the filename might be sufficient.  But the cost of opening a
    # file that we'll open and parse right away anyway is rather minimal, though it would
    # save a syscall.
    with open(path, "rb") as fp:
        data = fp.read(11)
        if data.startswith(b"BCSymbolMap"):
            return DifKind.BcSymbolMap
        elif data.startswith(b"<?xml"):
            return DifKind.UuidMap
        elif data.startswith(b"{"):
            return DifKind.JsonObject
        elif data.startswith(b"["):
            return DifKind.DartSymbolMap
        elif data.startswith(_DXIL_HEADER):
            return DifKind.Dxil
        else:
            return DifKind.Object


def _shader_debug_id(debug_id: str | None) -> str:
    if debug_id is None:
        raise BadDif("Missing debug_id for dxil")
    try:
        return normalize_debug_id(debug_id)
    except SymbolicError as e:
        raise BadDif(f"Invalid debug_id for dxil: {e}")


def detect_dif_from_path(
    path: str,
    name: str | None = None,
    debug_id: str | None = None,
    accept_unknown: bool = False,
    code_id: str | None = None,
    shader_group: str | None = None,
) -> list[DifMeta]:
    """Detects which kind of Debug Information File (DIF) the file at `path` is.

    :param accept_unknown: If this is ``False`` an exception will be logged with the error
       when a file which is not a known DIF is found.  This is useful for when ingesting ZIP
       files directly from Apple App Store Connect which you know will also contain files
       which are not DIFs.

    :returns: an array since an Archive can contain more than one Object.

    :raises BadDif: If the file is not a valid DIF.
    """
    # Proguard files have a path or a name like (proguard/UUID.txt) or
    # (proguard/mapping-UUID.txt).
    proguard_id = _analyze_progard_filename(path) or _analyze_progard_filename(name)
    if proguard_id is not None:
        data = {"features": ["mapping"]}
        return [
            DifMeta(
                file_format="proguard",
                arch="any",
                debug_id=proguard_id,
                code_id=None,
                path=path,
                name=name,
                data=data,
            )
        ]

    dif_kind = determine_dif_kind(path)
    if dif_kind == DifKind.BcSymbolMap:
        if debug_id is None:
            # In theory we could also parse debug_id from the filename here.  However we
            # would need to validate that it is a valid debug_id ourselves as symbolic does
            # not expose this yet.
            raise BadDif("Missing debug_id for BCSymbolMap")
        try:
            BcSymbolMap.open(path)
        except SymbolicError as e:
            logger.debug("File failed to load as BCSymbolmap: %s", path)
            raise BadDif("Invalid BCSymbolMap: %s" % e)
        else:
            logger.debug("File loaded as BCSymbolMap: %s", path)
            return [
                DifMeta(
                    file_format="bcsymbolmap", arch="any", debug_id=debug_id, name=name, path=path
                )
            ]
    elif dif_kind == DifKind.UuidMap:
        if debug_id is None:
            # Assume the basename is the debug_id, if it wasn't symbolic will fail.  This is
            # required for when we get called for files extracted from a zipfile.
            basename = os.path.basename(path)
            try:
                debug_id = normalize_debug_id(os.path.splitext(basename)[0])
            except SymbolicError as e:
                logger.debug("Filename does not look like a debug ID: %s", path)
                raise BadDif("Invalid UuidMap: %s" % e)
        try:
            UuidMapping.from_plist(debug_id, path)
        except SymbolicError as e:
            logger.debug("File failed to load as UUIDMap: %s", path)
            raise BadDif("Invalid UuidMap: %s" % e)
        else:
            logger.debug("File loaded as UUIDMap: %s", path)
            return [
                DifMeta(file_format="uuidmap", arch="any", debug_id=debug_id, name=name, path=path)
            ]
    elif dif_kind == DifKind.JsonObject:
        data = _load_json(path)
        if _is_source_map(data):
            return _detect_wasm_source_map(data, path, name, debug_id)
        return _detect_il2cpp(path, name, debug_id)
    elif dif_kind == DifKind.DartSymbolMap:
        if debug_id is None:
            raise BadDif("Missing debug_id for dartsymbolmap")
        try:
            with open(path, "rb") as fp:
                data = json.load(fp)
                # Validate it's an array with even number of elements
                if not isinstance(data, list):
                    raise BadDif("dartsymbolmap must be a JSON array")
                if len(data) % 2 != 0:
                    raise BadDif("dartsymbolmap array must have an even number of elements")
        except json.JSONDecodeError as e:
            logger.debug("File failed to load as dartsymbolmap: %s", path)
            raise BadDif("Invalid dartsymbolmap: %s" % e)
        except BadDif:
            raise
        except Exception as e:
            logger.debug("File failed validation as dartsymbolmap: %s", path)
            raise BadDif("Invalid dartsymbolmap format: %s" % e)
        else:
            logger.debug("File loaded as dartsymbolmap: %s", path)
            data = {"features": ["mapping"]}
            return [
                DifMeta(
                    file_format="dartsymbolmap",
                    arch="any",
                    debug_id=debug_id,
                    name=name,
                    path=path,
                    data=data,
                )
            ]
    elif dif_kind == DifKind.Dxil:
        if code_id is not None:
            code_id = normalize_shader_code_id(code_id)
            if code_id is None:
                raise BadDif("Invalid code_id for dxil (expected 16 hex characters)")
        shader_group = (shader_group or "").strip()
        if len(shader_group) > SHADER_GROUP_MAX_LENGTH:
            raise BadDif(
                f"Invalid shader_group for dxil (max {SHADER_GROUP_MAX_LENGTH} characters)"
            )
        logger.debug("File loaded as dxil: %s", path)
        dxil_data: dict[str, Any] = {"features": ["symtab"]}
        if shader_group:
            dxil_data["shader_group"] = shader_group
        return [
            DifMeta(
                file_format="dxil",
                arch="any",
                debug_id=_shader_debug_id(debug_id),
                code_id=code_id,
                name=name,
                path=path,
                data=dxil_data,
            )
        ]
    else:
        # native debug information files (MachO, ELF or Breakpad)
        try:
            archive = Archive.open(path)
        except ObjectErrorUnsupportedObject as e:
            raise BadDif("Unsupported debug information file: %s" % e)
        except SymbolicError as e:
            if accept_unknown:
                level = logging.DEBUG
            else:
                level = logging.WARNING
            logger.log(level, "dsymfile.bad-fat-object", exc_info=True)
            raise BadDif("Invalid debug information file: %s" % e)
        else:
            objs = []
            for obj in archive.iter_objects():
                objs.append(DifMeta.from_object(obj, path, name=name, debug_id=debug_id))
            logger.debug("File is Archive with %s objects: %s", len(objs), path)
            return objs


def create_debug_file_from_dif(
    to_create: Iterable[DifMeta], project: Project
) -> list[ProjectDebugFile]:
    """Create a ProjectDebugFile from a dif (Debug Information File) and
    return an array of created objects.
    """
    exclusive_objectstore_write = features.has(
        "organizations:objectstore-debugfiles-exclusive-write", project.organization
    )
    rv = []
    for meta in to_create:
        with open(meta.path, "rb") as f:
            if exclusive_objectstore_write:
                dif, created = create_dif_from_fileobj(project, meta, f)
            else:
                checksum, _ = _get_fileobj_checksum_and_size(f)
                if find_existing_dif(project, meta, checksum) is not None:
                    continue
                file = File.objects.create(
                    name=meta.debug_id,
                    type="project.dif",
                    headers={"Content-Type": DIF_MIMETYPES[meta.file_format]},
                )
                file.putfile(f)
                try:
                    dif, created = create_dif_from_file(project, meta, file)
                except Exception:
                    try:
                        file.delete()
                    except ProtectedError:
                        pass
                    raise
                if not created:
                    file.delete()
            if created:
                rv.append(dif)
    return rv


def create_files_from_dif_zip(
    fileobj: IO[bytes] | zipfile.ZipFile, project: Project, accept_unknown: bool = False
) -> list[ProjectDebugFile]:
    """Creates all missing debug files from the given zip file.  This
    returns a list of all files created.
    """
    from sentry.lang.native.sources import record_last_upload

    scratchpad = tempfile.mkdtemp()
    try:
        safe_extract_zip(fileobj, scratchpad)
        to_create: list[DifMeta] = []

        for dirpath, dirnames, filenames in os.walk(scratchpad):
            for fn in filenames:
                fn = os.path.join(dirpath, fn)
                try:
                    difs = detect_dif_from_path(fn, accept_unknown=accept_unknown)
                except BadDif:
                    difs = []
                to_create = to_create + difs

        rv = create_debug_file_from_dif(to_create, project)

        record_last_upload(project)

        return rv
    finally:
        shutil.rmtree(scratchpad)


class DIFCache:
    @property
    def cache_path(self) -> str:
        cache_path = settings.SENTRY_DSYM_CACHE_PATH
        return cache_path

    def get_project_path(self, project: Project) -> str:
        return os.path.join(self.cache_path, str(project.id))

    def fetch_difs(
        self, project: Project, debug_ids: Iterable[str], features: Iterable[str] | None = None
    ) -> Mapping[str, str]:
        """Given some ids returns an id to path mapping for where the
        debug symbol files are on the FS.
        """
        debug_ids = [str(debug_id).lower() for debug_id in debug_ids]
        difs = ProjectDebugFile.objects.find_by_debug_ids(project, debug_ids, features)

        rv = {}
        for debug_id, dif in difs.items():
            dif_path = os.path.join(self.get_project_path(project), debug_id)
            try:
                os.stat(dif_path)
            except OSError as e:
                if e.errno != errno.ENOENT:
                    raise
                dif.save_to(dif_path)
            rv[debug_id] = dif_path

        return rv

    def clear_old_entries(self) -> None:
        clear_cached_files(self.cache_path)


ProjectDebugFile.difcache = DIFCache()
