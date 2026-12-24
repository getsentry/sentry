from __future__ import annotations

import os
import tempfile
import time
import zipfile
from io import BytesIO
from pathlib import Path
from typing import IO, Any
from unittest.mock import MagicMock, patch

import pytest
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from objectstore_client import Session
from symbolic.debuginfo import Archive

from sentry.models.debugfile import (
    BadDif,
    DifMeta,
    ProjectDebugFile,
    create_debug_file_from_dif,
    create_dif_from_file,
    create_dif_from_fileobj,
    create_files_from_dif_zip,
    detect_dif_from_path,
    get_debug_id_from_dif_request,
)
from sentry.models.files.file import File
from sentry.objectstore import UsecaseId, get_session
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.objectstore import debug_files_test_both_backends
from sentry.testutils.skips import requires_objectstore

# This is obviously a freely generated UUID and not the checksum UUID.
# This is permissible if users want to send different UUIDs
PROGUARD_UUID = "6dc7fdb0-d2fb-4c8e-9d6b-bb1aa98929b1"
PROGUARD_SOURCE = b"""\
org.slf4j.helpers.Util$ClassContextSecurityManager -> org.a.b.g$a:
65:65:void <init>() -> <init>
67:67:java.lang.Class[] getClassContext() -> getClassContext
65:65:void <init>(org.slf4j.helpers.Util$1) -> <init>
"""


def get_local_fixture_path(name: str) -> str:
    return os.path.join(os.path.dirname(__file__), "fixtures", name)


class DebugFileTest(TestCase):
    def test_delete_dif(self) -> None:
        dif = self.create_dif_file(
            debug_id="dfb8e43a-f242-3d73-a453-aeb6a777ef75-feedface", features=["debug", "unwind"]
        )

        dif_id = dif.id
        file_id = dif.file_id
        dif.delete()

        assert not ProjectDebugFile.objects.filter(id=dif_id).exists()
        assert not File.objects.filter(id=file_id).exists()

    def test_delete_shared_file_keeps_file_until_last_reference_removed(self) -> None:
        file = self.create_file(
            name="shared.dSYM",
            type="project.dif",
            headers={"Content-Type": "application/x-mach-binary"},
        )
        file.putfile(ContentFile(b""))

        dif1 = self.create_dif_file(
            debug_id="00000000-0000-0000-0000-000000000000",
            file=file,
        )
        dif2 = self.create_dif_file(
            debug_id="11111111-1111-1111-1111-111111111111",
            file=file,
        )

        dif1.delete()

        assert not ProjectDebugFile.objects.filter(id=dif1.id).exists()
        assert ProjectDebugFile.objects.filter(id=dif2.id).exists()
        assert File.objects.filter(id=file.id).exists()

        dif2.delete()

        assert not ProjectDebugFile.objects.filter(id=dif2.id).exists()
        assert not File.objects.filter(id=file.id).exists()

    def test_find_dif_by_debug_id(self) -> None:
        debug_id1 = "dfb8e43a-f242-3d73-a453-aeb6a777ef75"
        debug_id2 = "19bd7a09-3e31-4911-a5cd-8e829b845407"
        debug_id3 = "7d402821-fae6-4ebc-bbb2-152f8e3b3352"

        self.create_dif_file(debug_id=debug_id1)
        dif1 = self.create_dif_file(debug_id=debug_id1)
        dif2 = self.create_dif_file(debug_id=debug_id2)

        difs = ProjectDebugFile.objects.find_by_debug_ids(
            project=self.project, debug_ids=[debug_id1, debug_id2, debug_id3]
        )

        assert difs[debug_id1].id == dif1.id
        assert difs[debug_id2].id == dif2.id
        assert debug_id3 not in difs

    def test_find_dif_by_feature(self) -> None:
        debug_id1 = "dfb8e43a-f242-3d73-a453-aeb6a777ef75"
        debug_id2 = "19bd7a09-3e31-4911-a5cd-8e829b845407"
        debug_id3 = "7d402821-fae6-4ebc-bbb2-152f8e3b3352"

        self.create_dif_file(debug_id=debug_id1, features=["debug"])
        dif1 = self.create_dif_file(debug_id=debug_id1, features=["debug"])
        self.create_dif_file(debug_id=debug_id1, features=["unwind"])
        dif2 = self.create_dif_file(debug_id=debug_id2)

        difs = ProjectDebugFile.objects.find_by_debug_ids(
            project=self.project, debug_ids=[debug_id1, debug_id2, debug_id3], features=["debug"]
        )

        assert difs[debug_id1].id == dif1.id
        assert difs[debug_id2].id == dif2.id
        assert debug_id3 not in difs

    def test_find_dif_by_features(self) -> None:
        debug_id1 = "dfb8e43a-f242-3d73-a453-aeb6a777ef75"
        debug_id2 = "19bd7a09-3e31-4911-a5cd-8e829b845407"
        debug_id3 = "7d402821-fae6-4ebc-bbb2-152f8e3b3352"

        dif1 = self.create_dif_file(debug_id=debug_id1, features=["debug", "unwind"])
        self.create_dif_file(debug_id=debug_id1, features=["debug"])
        self.create_dif_file(debug_id=debug_id1, features=["unwind"])
        dif2 = self.create_dif_file(debug_id=debug_id2)

        difs = ProjectDebugFile.objects.find_by_debug_ids(
            project=self.project,
            debug_ids=[debug_id1, debug_id2, debug_id3],
            features=["debug", "unwind"],
        )

        assert difs[debug_id1].id == dif1.id
        assert difs[debug_id2].id == dif2.id
        assert debug_id3 not in difs

    def test_find_legacy_dif_by_features(self) -> None:
        debug_id1 = "dfb8e43a-f242-3d73-a453-aeb6a777ef75"
        self.create_dif_file(debug_id=debug_id1)
        dif1 = self.create_dif_file(debug_id=debug_id1)

        # XXX: If no file has features, in a group, the newest one is chosen,
        # regardless of the required feature set.
        difs = ProjectDebugFile.objects.find_by_debug_ids(
            project=self.project, debug_ids=[debug_id1], features=["debug"]
        )
        assert difs[debug_id1].id == dif1.id

    def test_find_dif_miss_by_features(self) -> None:
        debug_id = "dfb8e43a-f242-3d73-a453-aeb6a777ef75"
        self.create_dif_file(debug_id=debug_id, features=[])

        difs = ProjectDebugFile.objects.find_by_debug_ids(
            project=self.project, debug_ids=[debug_id], features=["debug"]
        )
        assert debug_id not in difs

    def test_find_missing(self) -> None:
        dif = self.create_dif_file(debug_id="dfb8e43a-f242-3d73-a453-aeb6a777ef75-feedface")
        assert dif.checksum is not None
        ret = ProjectDebugFile.objects.find_missing([dif.checksum, "a" * 40], self.project)
        assert ret == ["a" * 40]

    def test_file_extension_dartsymbolmap(self) -> None:
        """Test that dartsymbolmap files return .json file extension."""
        # Create a file with dartsymbolmap content type
        file = File.objects.create(
            name="dartsymbolmap",
            type="project.dif",
            headers={"Content-Type": "application/x-dartsymbolmap+json"},
        )

        # Create a ProjectDebugFile
        dif = ProjectDebugFile.objects.create(
            file=file,
            checksum="test-checksum",
            object_name="dartsymbolmap",
            cpu_name="any",
            project_id=self.project.id,
            debug_id="b8e43a-f242-3d73-a453-aeb6a777ef75",
            data={"features": ["mapping"]},
        )

        # Verify that file_extension returns .json
        assert dif.file_extension == ".json"

    def test_file_extension_wasmsourcemap(self) -> None:
        """Test that wasmsourcemap files return .wasm.map file extension."""
        # Create a file with wasmsourcemap content type
        file = self.create_file(
            name="main.dart.wasm.map",
            type="project.dif",
            headers={"Content-Type": "application/x-wasm-sourcemap+json"},
        )

        # Create a ProjectDebugFile
        dif = self.create_dif_file(
            file=file,
            object_name="main.dart.wasm.map",
            cpu_name="any",
            debug_id="bda18fd8-5d4a-4eb8-9302-2d6bfad846b1",
            data={},
        )

        # Verify that file_extension returns .wasm.map and that the format returns wasmsourcemap
        assert dif.file_extension == ".wasm.map"
        assert dif.file_format == "wasmsourcemap"

    def test_file_extension_macho_dbg(self) -> None:
        """Test that macho files return empty file extension."""
        file = File.objects.create(
            name="foo",
            type="project.dif",
            headers={"Content-Type": "application/x-mach-binary"},
        )

        dif = ProjectDebugFile.objects.create(
            file=file,
            checksum="test-checksum",
            object_name="foo",
            cpu_name="x86_64",
            project_id=self.project.id,
            debug_id="b8e43a-f242-3d73-a453-aeb6a777ef75",
            data={"type": "dbg"},
        )

        assert dif.file_extension == ".debug"

    def test_file_extension_macho_exe(self) -> None:
        file = File.objects.create(
            name="foo",
            type="project.dif",
            headers={"Content-Type": "application/x-mach-binary"},
        )

        dif = ProjectDebugFile.objects.create(
            file=file,
            checksum="test-checksum",
            object_name="foo",
            cpu_name="x86_64",
            project_id=self.project.id,
            debug_id="b8e43a-f242-3d73-a453-aeb6a777ef75",
            data={"type": "exe"},
        )

        assert dif.file_extension == ""

    def test_file_extension_macho_lib(self) -> None:
        file = File.objects.create(
            name="foo",
            type="project.dif",
            headers={"Content-Type": "application/x-mach-binary"},
        )

        dif = ProjectDebugFile.objects.create(
            file=file,
            checksum="test-checksum",
            object_name="foo",
            cpu_name="x86_64",
            project_id=self.project.id,
            debug_id="b8e43a-f242-3d73-a453-aeb6a777ef75",
            data={"type": "lib"},
        )

        assert dif.file_extension == ""


class DebugFileObjectstoreTest(TestCase):
    """Tests for Objectstore-backed debug files."""

    def _get_session(self) -> Session:
        return get_session(UsecaseId.DEBUG_FILES, self.project)

    def _create_objectstore_dif(
        self, content: bytes = b"test-content", **kwargs: object
    ) -> ProjectDebugFile:
        storage_path = self._get_session().put(content, compress="zstd")
        defaults = {
            "debug_id": "dfb8e43a-f242-3d73-a453-aeb6a777ef75",
            "project_id": self.project.id,
            "object_name": "test.dSYM",
            "cpu_name": "x86_64",
            "checksum": "a" * 40,
            "storage_path": storage_path,
            "content_type": "application/x-mach-binary",
            "file_size": len(content),
            "date_created": timezone.now(),
        }
        defaults.update(kwargs)
        return ProjectDebugFile.objects.create(**defaults)

    def _create_non_objectstore_dif(
        self, debug_id: str = "dfb8e43a-f242-3d73-a453-aeb6a777ef75", **kwargs: object
    ) -> ProjectDebugFile:
        return self.create_dif_file(self.project, debug_id=debug_id, **kwargs)

    @requires_objectstore
    def test_metadata_reads_from_new_columns_when_storage_path_set(self) -> None:
        ts = timezone.now()
        dif = self._create_objectstore_dif(
            content_type="text/x-proguard+plain",
            file_size=9999,
            date_created=ts,
        )

        assert dif.get_content_type() == "text/x-proguard+plain"
        assert dif.get_file_size() == 9999
        assert dif.get_date_created() == ts
        assert dif.file_format == "proguard"

    def test_metadata_reads_from_file_columns_when_file_set(self) -> None:
        dif = self._create_non_objectstore_dif()

        assert dif.get_content_type() == "application/x-mach-binary"
        assert dif.file is not None
        assert dif.get_file_size() == dif.file.size
        assert dif.get_date_created() == dif.file.timestamp

    @requires_objectstore
    def test_get_file(self) -> None:
        dif = self._create_objectstore_dif()

        assert dif.get_file().read() == b"test-content"

    @requires_objectstore
    def test_save_to(self) -> None:
        dif = self._create_objectstore_dif()

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "output")
            dif.save_to(path)

            with open(path, "rb") as f:
                assert f.read() == b"test-content"

    @requires_objectstore
    def test_delete(self) -> None:
        dif = self._create_objectstore_dif()
        storage_path = dif.storage_path
        assert storage_path is not None
        dif_id = dif.id
        dif.delete()

        assert not ProjectDebugFile.objects.filter(id=dif_id).exists()
        assert self._get_session().get(storage_path) is None

    @requires_objectstore
    def test_retention_cleanup_leaves_object_to_expire(self) -> None:
        dif = self._create_objectstore_dif()
        storage_path = dif.storage_path
        assert storage_path is not None
        dif_id = dif.id
        with patch.dict(os.environ, {"_SENTRY_CLEANUP": "1"}):
            dif.delete()

        assert not ProjectDebugFile.objects.filter(id=dif_id).exists()
        assert self._get_session().head(storage_path) is not None


class CreateDebugFileTest(APITestCase):
    def _create_meta(self, **kwargs: object) -> DifMeta:
        args: dict[str, Any] = {
            "file_format": "macho",
            "arch": "x86_64",
            "debug_id": "67e9247c-814e-392b-a027-dbde6748fcbf",
            "data": {"features": ["debug"]},
            "path": "crash.dsym",
        }

        args.update(kwargs)
        return DifMeta(**args)

    def create_dif(self, file: File, **kwargs: object) -> tuple[ProjectDebugFile, bool]:
        if file.size is None:
            file.size = 0
            file.save(update_fields=["size"])
        return create_dif_from_file(self.project, self._create_meta(**kwargs), file)

    def create_dif_from_fileobj(
        self, fileobj: IO[bytes], **kwargs: object
    ) -> tuple[ProjectDebugFile, bool]:
        return create_dif_from_fileobj(self.project, self._create_meta(**kwargs), fileobj)

    def create_stored_file(self, content: bytes) -> File:
        file = self.create_file(name="crash.dsym")
        file.putfile(ContentFile(content))
        return file

    def create_dual_written_dif(self, content: bytes) -> ProjectDebugFile:
        # Existing dual-written rows remain supported even though new writes use one backend.
        dif, created = self.create_dif_from_fileobj(BytesIO(content))
        assert created
        dif.update(file=self.create_stored_file(content))
        return dif

    @patch("sentry.models.debugfile.get_session")
    def test_create_dif_from_file(self, get_session: MagicMock) -> None:
        file = self.create_stored_file(b"debug symbols")
        dif, created = self.create_dif(file)

        get_session.assert_not_called()
        assert dif.storage_path is None
        assert dif.get_file().read() == b"debug symbols"

        assert created
        assert dif is not None
        assert dif.file is not None
        assert dif.file.type == "project.dif"
        assert "Content-Type" in dif.file.headers
        assert ProjectDebugFile.objects.filter(id=dif.id).exists()

    def test_create_dif_rejects_unknown_format(self) -> None:
        meta = DifMeta(
            file_format="unknown",
            arch="x86_64",
            debug_id="67e9247c-814e-392b-a027-dbde6748fcbf",
            path="unknown.dif",
        )

        with pytest.raises(TypeError, match="unknown dif type 'unknown'"):
            create_dif_from_file(self.project, meta, self.create_stored_file(b"debug symbols"))

    @requires_objectstore
    def test_exclusive_objectstore_create_dif_from_fileobj(self) -> None:
        content = b"objectstore-dif-content"
        checksum = "46b15fc7714307c2d13a1e42651ba92245662ab0"
        dif, created = self.create_dif_from_fileobj(BytesIO(content))

        assert created
        assert dif.file is None
        assert dif.storage_path is not None
        assert dif.checksum == checksum
        assert dif.content_type == "application/x-mach-binary"
        assert dif.file_size == len(content)
        assert dif.get_file().read() == content

    @patch("sentry.models.debugfile.get_session")
    def test_exclusive_objectstore_dif_is_idempotent(self, get_session: MagicMock) -> None:
        content = b"objectstore-dif-content"
        get_session.return_value.put.return_value = "storage-path"

        with self.feature("organizations:objectstore-debugfiles-exclusive-write"):
            first, first_created = self.create_dif_from_fileobj(BytesIO(content))
            second, second_created = self.create_dif_from_fileobj(BytesIO(content))

        assert first_created
        assert not second_created
        assert first.id == second.id
        get_session.return_value.put.assert_called_once()

    @patch("sentry.models.debugfile.ProjectDebugFile.objects.create")
    @patch("sentry.models.debugfile.get_session")
    def test_exclusive_objectstore_dif_cleans_up_after_database_error(
        self, get_session: MagicMock, create: MagicMock
    ) -> None:
        get_session.return_value.put.return_value = "storage-path"
        create.side_effect = RuntimeError

        with (
            self.feature("organizations:objectstore-debugfiles-exclusive-write"),
            pytest.raises(RuntimeError),
        ):
            self.create_dif_from_fileobj(BytesIO(b"objectstore-dif-content"))

        get_session.return_value.delete.assert_called_once_with("storage-path")

    @requires_objectstore
    # Patch the module's own `time` reference. Patching `time.sleep` would also count the sleeps of
    # every other thread in the test process.
    @patch("sentry.utils.retries.time")
    @patch("sentry.models.debugfile.get_session")
    def test_exclusive_objectstore_write_failure_does_not_create_file(
        self, get_session: MagicMock, retries_time: MagicMock
    ) -> None:
        get_session.return_value.put.side_effect = RuntimeError
        with (
            self.feature("organizations:objectstore-debugfiles-exclusive-write"),
            pytest.raises(RuntimeError),
        ):
            self.create_dif_from_fileobj(BytesIO(b"objectstore-dif-content"))

        assert get_session.return_value.put.call_count == 3
        assert retries_time.sleep.call_count == 2
        assert not ProjectDebugFile.objects.filter(project_id=self.project.id).exists()
        assert not File.objects.filter(type="project.dif").exists()

    @patch("sentry.models.debugfile.create_dif_from_file", side_effect=RuntimeError)
    def test_create_debug_file_cleans_up_legacy_file_after_create_error(
        self, create_dif: MagicMock
    ) -> None:
        with tempfile.NamedTemporaryFile() as file:
            file.write(b"debug symbols")
            file.flush()

            with pytest.raises(RuntimeError):
                create_debug_file_from_dif([self._create_meta(path=file.name)], self.project)

        assert not File.objects.filter(name=self._create_meta().debug_id).exists()

    def test_legacy_zip_reupload_skips_file_creation(self) -> None:
        archive = BytesIO()
        with zipfile.ZipFile(archive, "w") as zip_file:
            zip_file.writestr(f"proguard/{PROGUARD_UUID}.txt", PROGUARD_SOURCE)

        first_upload = create_files_from_dif_zip(BytesIO(archive.getvalue()), self.project)
        file_count = File.objects.count()

        with patch("sentry.models.debugfile.File.putfile") as putfile:
            second_upload = create_files_from_dif_zip(BytesIO(archive.getvalue()), self.project)

        assert len(first_upload) == 1
        assert second_upload == []
        putfile.assert_not_called()
        assert File.objects.count() == file_count

    @requires_objectstore
    def test_delete_dual_written_dif(self) -> None:
        content = b"objectstore-dif-content"
        dif = self.create_dual_written_dif(content)
        file_id = dif.file_id
        storage_path = dif.storage_path
        assert file_id is not None
        assert storage_path is not None

        dif.delete()

        assert not File.objects.filter(id=file_id).exists()
        session = get_session(UsecaseId.DEBUG_FILES, self.project)
        assert session.get(storage_path) is None

    @requires_objectstore
    def test_read_prefers_objectstore_when_available(self) -> None:
        legacy_content = b"legacy-content"
        objectstore_content = b"objectstore-content"
        dif = self.create_dual_written_dif(legacy_content)
        storage_path = dif.storage_path
        assert storage_path is not None
        session = get_session(UsecaseId.DEBUG_FILES, self.project)
        session.delete(storage_path)
        replacement_storage_path = session.put(objectstore_content, compress="none")
        dif.storage_path = replacement_storage_path
        dif.save(update_fields=["storage_path"])

        assert dif.file is not None
        assert dif.file.getfile().read() == legacy_content
        assert dif.get_file().read() == objectstore_content

    @requires_objectstore
    def test_read_does_not_fall_back_when_objectstore_read_fails(self) -> None:
        dif = self.create_dual_written_dif(b"legacy-content")
        with patch.object(dif, "get_objectstore_session") as get_session:
            get_session.return_value.get.side_effect = RuntimeError("Objectstore unavailable")
            with pytest.raises(RuntimeError):
                dif.get_file()

    def test_keep_disjoint_difs(self) -> None:
        file = self.create_stored_file(b"unwind symbols")
        dif1, created1 = self.create_dif(file=file, data={"features": ["unwind"]})

        file = self.create_stored_file(b"debug symbols")
        dif2, created2 = self.create_dif(file=file, data={"features": ["debug"]})

        assert created1 and created2
        assert ProjectDebugFile.objects.filter(id=dif1.id).exists()
        assert ProjectDebugFile.objects.filter(id=dif2.id).exists()

    def test_keep_overlapping_difs(self) -> None:
        file = self.create_stored_file(b"symtab unwind symbols")
        dif1, created1 = self.create_dif(file=file, data={"features": ["symtab", "unwind"]})

        file = self.create_stored_file(b"symtab debug symbols")
        dif2, created2 = self.create_dif(file=file, data={"features": ["symtab", "debug"]})

        assert created1 and created2
        assert ProjectDebugFile.objects.filter(id=dif1.id).exists()
        assert ProjectDebugFile.objects.filter(id=dif2.id).exists()

    def test_keep_latest_dif(self) -> None:
        file = self.create_stored_file(b"debug unwind symbols")
        dif1, created1 = self.create_dif(file=file, data={"features": ["debug", "unwind"]})

        file = self.create_stored_file(b"debug symbols")
        dif2, created2 = self.create_dif(file=file, data={"features": ["debug"]})

        file = self.create_stored_file(b"symbols")
        dif3, created3 = self.create_dif(file=file, data={"features": []})

        # XXX: dif2 and dif3 would actually be redundant, but since they are more
        # recent than dif1 we keep both of them. This assumes that newer uploads
        # might contain more specific debug information and should therefore
        # receive precedence over older ones.
        assert created1 and created2 and created3
        assert ProjectDebugFile.objects.filter(id=dif1.id).exists()
        assert ProjectDebugFile.objects.filter(id=dif2.id).exists()
        assert ProjectDebugFile.objects.filter(id=dif3.id).exists()

    def test_skip_redundant_dif(self) -> None:
        file = self.create_file(
            name="crash.dsym", checksum="dc1e3f3e411979d336c3057cce64294f3420f93a"
        )
        dif1, created1 = self.create_dif(file)

        file = self.create_file(
            name="crash.dsym", checksum="dc1e3f3e411979d336c3057cce64294f3420f93a"
        )
        dif2, created2 = self.create_dif(file)

        assert created1
        assert not created2
        assert dif1 == dif2

    def test_keep_wasm_source_map_with_its_module(self) -> None:
        # The CLI may upload the map before the module. Both share the debug id.
        file = self.create_stored_file(b"source map")
        source_map, created1 = self.create_dif(
            file=file, file_format="wasmsourcemap", arch="any", data={"features": []}
        )

        file = self.create_stored_file(b"wasm module")
        module, created2 = self.create_dif(
            file=file, file_format="wasm", arch="wasm32", data={"features": ["symtab", "debug"]}
        )

        assert created1 and created2
        assert ProjectDebugFile.objects.filter(id=source_map.id).exists()
        assert ProjectDebugFile.objects.filter(id=module.id).exists()

    def test_keep_module_without_features_when_map_is_newer(self) -> None:
        # A fully stripped module has no features. The newer map must not make the generic rule
        # treat it as redundant.
        file = self.create_stored_file(b"stripped wasm module")
        module, _ = self.create_dif(
            file=file, file_format="wasm", arch="wasm32", data={"features": []}
        )

        file = self.create_stored_file(b"source map")
        source_map, _ = self.create_dif(
            file=file, file_format="wasmsourcemap", arch="any", data={"features": []}
        )

        assert ProjectDebugFile.objects.filter(id=module.id).exists()
        assert ProjectDebugFile.objects.filter(id=source_map.id).exists()

    def test_remove_older_module_when_map_is_newest(self) -> None:
        # The generic rule still replaces an older module, even when a map is the newest file.
        file = self.create_stored_file(b"first wasm module")
        old_module, _ = self.create_dif(
            file=file, file_format="wasm", arch="wasm32", data={"features": []}
        )

        file = self.create_stored_file(b"second wasm module")
        new_module, _ = self.create_dif(
            file=file, file_format="wasm", arch="wasm32", data={"features": []}
        )

        file = self.create_stored_file(b"source map")
        source_map, _ = self.create_dif(
            file=file, file_format="wasmsourcemap", arch="any", data={"features": []}
        )

        assert not ProjectDebugFile.objects.filter(id=old_module.id).exists()
        assert ProjectDebugFile.objects.filter(id=new_module.id).exists()
        assert ProjectDebugFile.objects.filter(id=source_map.id).exists()

    def test_remove_older_wasm_source_map(self) -> None:
        file = self.create_stored_file(b"wasm module")
        module, _ = self.create_dif(
            file=file, file_format="wasm", arch="wasm32", data={"features": ["symtab", "debug"]}
        )

        file = self.create_stored_file(b"first source map")
        old_map, _ = self.create_dif(
            file=file, file_format="wasmsourcemap", arch="any", data={"features": []}
        )

        file = self.create_stored_file(b"second source map")
        new_map, _ = self.create_dif(
            file=file, file_format="wasmsourcemap", arch="any", data={"features": []}
        )

        assert not ProjectDebugFile.objects.filter(id=old_map.id).exists()
        assert ProjectDebugFile.objects.filter(id=new_map.id).exists()
        assert ProjectDebugFile.objects.filter(id=module.id).exists()

    def test_remove_redundant_dif(self) -> None:
        file = self.create_stored_file(b"first debug symbols")
        dif1, created1 = self.create_dif(file=file, data={"features": ["debug"]})

        file = self.create_stored_file(b"second debug symbols")
        dif2, created2 = self.create_dif(file=file, data={"features": ["debug"]})

        assert created1 and created2
        assert not ProjectDebugFile.objects.filter(id=dif1.id).exists()
        assert ProjectDebugFile.objects.filter(id=dif2.id).exists()

    def test_wasm_legacy_ids(self) -> None:
        wasm_path = get_local_fixture_path("index.wasm")
        obj = Archive.open(wasm_path)._get_object(0)
        meta = DifMeta.from_object(obj, wasm_path, name="index.wasm")

        file = self.create_file(name="index.wasm")
        with open(wasm_path, "rb") as f:
            file.putfile(f)

        dif, created = create_dif_from_file(self.project, meta, file)

        # Any `symbolic` version before 14.0.0a4 would've wrongly read the code ID
        # as "10da03eb5d63d750faab0fb8e7cc12a1c3". We now save that as the legacy code ID.
        #
        # The legacy debug ID is the first 16 bytes of the legacy code ID.
        assert dif.code_id == "da03eb5d63d750faab0fb8e7cc12a1c3"
        assert dif.debug_id == "da03eb5d-63d7-50fa-ab0f-b8e7cc12a1c3"
        assert dif.wasm_legacy_code_id == "10da03eb5d63d750faab0fb8e7cc12a1c3"
        assert dif.wasm_legacy_debug_id == "10da03eb-5d63-d750-faab-0fb8e7cc12a1"

    @requires_objectstore
    def test_wasm_legacy_ids_objectstore(self) -> None:
        wasm_path = get_local_fixture_path("index.wasm")
        obj = Archive.open(wasm_path)._get_object(0)
        meta = DifMeta.from_object(obj, wasm_path, name="index.wasm")

        with open(wasm_path, "rb") as f:
            dif, created = create_dif_from_fileobj(self.project, meta, f)

        # Any `symbolic` version before 14.0.0a4 would've wrongly read the code ID
        # as "10da03eb5d63d750faab0fb8e7cc12a1c3". We now save that as the legacy code ID.
        #
        # The legacy debug ID is the first 16 bytes of the legacy code ID.
        assert dif.code_id == "da03eb5d63d750faab0fb8e7cc12a1c3"
        assert dif.debug_id == "da03eb5d-63d7-50fa-ab0f-b8e7cc12a1c3"
        assert dif.wasm_legacy_code_id == "10da03eb5d63d750faab0fb8e7cc12a1c3"
        assert dif.wasm_legacy_debug_id == "10da03eb-5d63-d750-faab-0fb8e7cc12a1"


@debug_files_test_both_backends
class DebugFilesClearTest(APITestCase):
    def test_simple_cache_clear(self) -> None:
        project = self.create_project(name="foo")

        url = reverse(
            "sentry-api-0-dsym-files",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
            },
        )

        self.login_as(user=self.user)

        out = BytesIO()
        f = zipfile.ZipFile(out, "w")
        f.writestr("proguard/%s.txt" % PROGUARD_UUID, PROGUARD_SOURCE)
        f.writestr("ignored-file.txt", b"This is just some stuff")
        f.close()

        response = self.client.post(
            url,
            {
                "file": SimpleUploadedFile(
                    "symbols.zip", out.getvalue(), content_type="application/zip"
                )
            },
            format="multipart",
        )

        assert response.status_code == 201, response.content
        assert len(response.data) == 1
        assert response.data[0]["headers"] == {"Content-Type": "text/x-proguard+plain"}
        assert response.data[0]["sha1"] == "e6d3c5185dac63eddfdc1a5edfffa32d46103b44"
        assert response.data[0]["uuid"] == PROGUARD_UUID
        assert response.data[0]["objectName"] == "proguard-mapping"
        assert response.data[0]["cpuName"] == "any"
        assert response.data[0]["symbolType"] == "proguard"

        difs = ProjectDebugFile.difcache.fetch_difs(
            project=project, debug_ids=[PROGUARD_UUID], features=["mapping"]
        )
        assert len(difs) == 1
        assert os.path.isfile(difs[PROGUARD_UUID])

        # if we clear now, nothing happens
        ProjectDebugFile.difcache.clear_old_entries()
        assert os.path.isfile(difs[PROGUARD_UUID])

        # Put the time into the future
        real_time = time.time
        time.time = lambda: real_time() + 60 * 60 * 48
        try:
            ProjectDebugFile.difcache.clear_old_entries()
        finally:
            time.time = real_time

        # But it's gone now
        assert not os.path.isfile(difs[PROGUARD_UUID])


@pytest.mark.parametrize(
    ("path", "name", "uuid"),
    (
        (
            "/proguard/mapping-00000000-0000-0000-0000-000000000000.txt",
            None,
            "00000000-0000-0000-0000-000000000000",
        ),
        (
            "/proguard/00000000-0000-0000-0000-000000000000.txt",
            None,
            "00000000-0000-0000-0000-000000000000",
        ),
        (
            "/var/folders/x5/zw3gnf_x3ts0dwg56362ftrw0000gn/T/tmpbs2r93sr",
            "/proguard/mapping-00000000-0000-0000-0000-000000000000.txt",
            "00000000-0000-0000-0000-000000000000",
        ),
        (
            "/var/folders/x5/zw3gnf_x3ts0dwg56362ftrw0000gn/T/tmpbs2r93sr",
            "/proguard/00000000-0000-0000-0000-000000000000.txt",
            "00000000-0000-0000-0000-000000000000",
        ),
    ),
)
def test_proguard_files_detected(path: str, name: str | None, uuid: str) -> None:
    # ProGuard files are detected by the path/name, not the file contents.
    # So, the ProGuard check should not depend on the file existing.
    detected = detect_dif_from_path(path, name)

    assert len(detected) == 1

    (dif_meta,) = detected
    assert dif_meta.file_format == "proguard"
    assert dif_meta.debug_id == uuid
    assert dif_meta.data == {"features": ["mapping"]}


@pytest.mark.parametrize(
    ("path", "name"),
    (
        ("/var/folders/x5/zw3gnf_x3ts0dwg56362ftrw0000gn/T/tmpbs2r93sr", None),
        ("/var/folders/x5/zw3gnf_x3ts0dwg56362ftrw0000gn/T/tmpbs2r93sr", "not-a-proguard-file.txt"),
        (
            # Note: "/" missing from beginning of path
            "proguard/mapping-00000000-0000-0000-0000-000000000000.txt",
            None,
        ),
        (
            "/var/folders/x5/zw3gnf_x3ts0dwg56362ftrw0000gn/T/tmpbs2r93sr",
            # Note: "/" missing from beginning of path
            "proguard/mapping-00000000-0000-0000-0000-000000000000.txt",
        ),
    ),
)
def test_proguard_file_not_detected(path: str, name: str | None) -> None:
    with pytest.raises(FileNotFoundError):
        # If the file is not detected as a ProGuard file, detect_dif_from_path
        # attempts to open the file, which probably doesn't exist.
        # Note that if the path or name does exist as a file on the filesystem,
        # this test will fail.
        detect_dif_from_path(path, name)


def test_get_debug_id_from_dif_request_normalizes_debug_id() -> None:
    assert (
        get_debug_id_from_dif_request(
            name=None,
            debug_id="67E9247C814E392BA027DBDE6748FCBF",
        )
        == "67e9247c-814e-392b-a027-dbde6748fcbf"
    )


def test_get_debug_id_from_dif_request_invalid_debug_id_returns_none() -> None:
    assert get_debug_id_from_dif_request(name=None, debug_id="not-a-debug-id") is None


def test_get_debug_id_from_dif_request_reads_proguard_name() -> None:
    assert (
        get_debug_id_from_dif_request(
            name="/proguard/mapping-00000000-0000-0000-0000-000000000000.txt",
            debug_id=None,
        )
        == "00000000-0000-0000-0000-000000000000"
    )


def test_dartsymbolmap_file_detected() -> None:
    """Test that dartsymbolmap files are properly detected and validated."""
    # Create a temporary dartsymbolmap file (array format)
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as f:
        f.write('["ExceptionClass", "xyz", "DatabaseError", "abc"]')
        f.flush()

        detected = detect_dif_from_path(
            f.name, name="dartsymbolmap.json", debug_id="b8e43a-f242-3d73-a453-aeb6a777ef75"
        )

        assert len(detected) == 1
        dif_meta = detected[0]

        assert dif_meta.file_format == "dartsymbolmap"
        assert dif_meta.arch == "any"
        assert dif_meta.debug_id == "b8e43a-f242-3d73-a453-aeb6a777ef75"
        assert dif_meta.name == "dartsymbolmap.json"
        assert dif_meta.data == {"features": ["mapping"]}


def test_dartsymbolmap_file_odd_array_fails() -> None:
    """Test that dartsymbolmap with odd number of elements fails."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as f:
        f.write('["one", "two", "three"]')  # Odd number of elements
        f.flush()

        from sentry.models.debugfile import BadDif

        with pytest.raises(
            BadDif, match="dartsymbolmap array must have an even number of elements"
        ):
            detect_dif_from_path(
                f.name, name="dartsymbolmap.json", debug_id="b8e43a-f242-3d73-a453-aeb6a777ef75"
            )


def test_dartsymbolmap_file_dict_format() -> None:
    """Test that dict format JSON files are detected as Il2Cpp, not dartsymbolmap."""
    # Note: Files starting with '{' are detected as JsonObject files, not dartsymbolmap
    # This is because determine_dif_kind() checks for '{' before '[' and assigns JsonObject
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as f:
        f.write('{"xyz": "ExceptionClass", "abc": "DatabaseError"}')
        f.flush()

        # This will be detected as Il2Cpp, not dartsymbolmap
        detected = detect_dif_from_path(
            f.name, name="dartsymbolmap.json", debug_id="b8e43a-f242-3d73-a453-aeb6a777ef75"
        )

        assert len(detected) == 1
        dif_meta = detected[0]

        # Should be detected as il2cpp, not dartsymbolmap
        assert dif_meta.file_format == "il2cpp"
        assert dif_meta.debug_id == "b8e43a-f242-3d73-a453-aeb6a777ef75"


def test_dartsymbolmap_file_invalid_json() -> None:
    """Test that invalid JSON fails for dartsymbolmap."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as f:
        f.write("[invalid json")
        f.flush()

        from sentry.models.debugfile import BadDif

        with pytest.raises(BadDif, match="Invalid dartsymbolmap:"):
            detect_dif_from_path(
                f.name, name="dartsymbolmap.json", debug_id="b8e43a-f242-3d73-a453-aeb6a777ef75"
            )


def test_dartsymbolmap_file_missing_debug_id() -> None:
    """Test that dartsymbolmap without debug_id fails."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as f:
        f.write('["one", "two"]')
        f.flush()

        from sentry.models.debugfile import BadDif

        with pytest.raises(BadDif, match="Missing debug_id for dartsymbolmap"):
            detect_dif_from_path(f.name, name="dartsymbolmap.json", debug_id=None)


WASM_SOURCE_MAP = '{"version": 3, "sources": ["src/main.c"], "names": [], "mappings": "AAAA"}'


def _detect_json_file(tmp_path: Path, content: str, debug_id: str | None) -> list[DifMeta]:
    path = tmp_path / "main.wasm.map"
    path.write_text(content)
    return detect_dif_from_path(str(path), name="main.wasm.map", debug_id=debug_id)


def test_wasm_source_map_detected(tmp_path: Path) -> None:
    detected = _detect_json_file(
        tmp_path, WASM_SOURCE_MAP, debug_id="BDA18FD8-5D4A-4EB8-9302-2D6BFAD846B1"
    )

    assert len(detected) == 1
    dif_meta = detected[0]
    assert dif_meta.file_format == "wasmsourcemap"
    assert dif_meta.arch == "any"
    # Symbolicator looks files up by the normalized (lowercase) debug id.
    assert dif_meta.debug_id == "bda18fd8-5d4a-4eb8-9302-2d6bfad846b1"
    assert dif_meta.legacy_debug_id == "10bda18f-d85d-4a4e-b893-022d6bfad846"
    assert dif_meta.name == "main.wasm.map"
    assert dif_meta.data == {"features": []}


def test_wasm_source_map_unsupported_version(tmp_path: Path) -> None:
    content = '{"version": 4, "sources": [], "names": [], "mappings": "AAAA"}'

    with pytest.raises(BadDif, match="Unsupported source map version: 4"):
        _detect_json_file(tmp_path, content, debug_id="bda18fd8-5d4a-4eb8-9302-2d6bfad846b1")


def test_wasm_source_map_index_map_rejected(tmp_path: Path) -> None:
    content = '{"version": 3, "sections": [{"offset": {"line": 0, "column": 0}, "map": {}}]}'

    with pytest.raises(BadDif, match="Index source maps are not supported"):
        _detect_json_file(tmp_path, content, debug_id="bda18fd8-5d4a-4eb8-9302-2d6bfad846b1")


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b'{"version": 3, "mappings": "\xff"}', id="invalid utf-8"),
        pytest.param(b'{"a": ' + b"[" * 200_000 + b"]" * 200_000 + b"}", id="deep nesting"),
    ],
)
def test_json_debug_file_unreadable_is_bad_dif(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "main.wasm.map"
    path.write_bytes(content)

    with pytest.raises(BadDif, match="Invalid JSON"):
        detect_dif_from_path(str(path), name="main.wasm.map", debug_id=None)


def test_wasm_source_map_missing_debug_id(tmp_path: Path) -> None:
    with pytest.raises(BadDif, match="Missing debug_id for wasmsourcemap"):
        _detect_json_file(tmp_path, WASM_SOURCE_MAP, debug_id=None)


def test_wasm_source_map_invalid_debug_id(tmp_path: Path) -> None:
    with pytest.raises(BadDif, match="Invalid debug_id for wasmsourcemap"):
        _detect_json_file(tmp_path, WASM_SOURCE_MAP, debug_id="not-a-debug-id")


def test_wasm_source_map_embedded_debug_id(tmp_path: Path) -> None:
    # Emscripten writes the module's build id into the map, without hyphens.
    content = '{"version": 3, "debugId": "3B5EA884827C57BDAF43D4AEE910713C", "mappings": "AAAA"}'

    detected = _detect_json_file(tmp_path, content, debug_id=None)

    assert len(detected) == 1
    assert detected[0].file_format == "wasmsourcemap"
    assert detected[0].debug_id == "3b5ea884-827c-57bd-af43-d4aee910713c"


def test_js_source_map_without_debug_id_is_rejected(tmp_path: Path) -> None:
    # A JS map from `sourcemaps inject` looks like a WASM map, debugId included.
    path = tmp_path / "app.js.map"
    path.write_text(
        '{"version": 3, "debugId": "3b5ea884-827c-57bd-af43-d4aee910713c", "mappings": "AAAA"}'
    )

    with pytest.raises(BadDif, match="not named <module>.wasm.map"):
        detect_dif_from_path(str(path), debug_id=None)


def test_wasm_source_map_without_debug_id_uses_its_file_name(tmp_path: Path) -> None:
    # The zip upload path passes no name, only the extracted file's path.
    path = tmp_path / "app.wasm.map"
    path.write_text(
        '{"version": 3, "debugId": "3b5ea884-827c-57bd-af43-d4aee910713c", "mappings": "AAAA"}'
    )

    detected = detect_dif_from_path(str(path), debug_id=None)

    assert detected[0].file_format == "wasmsourcemap"


def test_wasm_source_map_embedded_debug_id_wins(tmp_path: Path) -> None:
    content = (
        '{"version": 3, "debugId": "3b5ea884-827c-57bd-af43-d4aee910713c", "mappings": "AAAA"}'
    )

    detected = _detect_json_file(tmp_path, content, debug_id="bda18fd8-5d4a-4eb8-9302-2d6bfad846b1")

    assert len(detected) == 1
    assert detected[0].debug_id == "3b5ea884-827c-57bd-af43-d4aee910713c"


def test_wasm_source_map_legacy_embedded_debug_id(tmp_path: Path) -> None:
    content = (
        '{"version": 3, "debug_id": "3b5ea884-827c-57bd-af43-d4aee910713c", "mappings": "AAAA"}'
    )

    detected = _detect_json_file(tmp_path, content, debug_id=None)

    assert len(detected) == 1
    assert detected[0].debug_id == "3b5ea884-827c-57bd-af43-d4aee910713c"


@pytest.mark.parametrize("embedded", ['"not-a-debug-id"', "42"])
def test_wasm_source_map_invalid_embedded_debug_id(tmp_path: Path, embedded: str) -> None:
    content = '{"version": 3, "debugId": %s, "mappings": "AAAA"}' % embedded

    with pytest.raises(BadDif, match="Invalid debugId in wasmsourcemap"):
        _detect_json_file(tmp_path, content, debug_id="bda18fd8-5d4a-4eb8-9302-2d6bfad846b1")


def test_il2cpp_still_detected_alongside_wasm_source_maps(tmp_path: Path) -> None:
    """A JSON object that is not a source map keeps being stored as il2cpp."""
    content = '{"/src/Game.cpp": {"12": {"cs_file": "Game.cs", "cs_line": 3}}}'

    detected = _detect_json_file(tmp_path, content, debug_id="bda18fd8-5d4a-4eb8-9302-2d6bfad846b1")

    assert len(detected) == 1
    assert detected[0].file_format == "il2cpp"
    assert detected[0].data is None
