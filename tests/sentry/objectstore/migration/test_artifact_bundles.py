from __future__ import annotations

from hashlib import sha1
from io import BytesIO
from unittest.mock import MagicMock, patch

import pytest

from sentry.models.artifactbundle import ArtifactBundle, ProjectArtifactBundle
from sentry.models.files.file import File
from sentry.objectstore.migration.artifact_bundles import (
    PostMigrationMetadata,
    commit,
    delete_corrupt_artifact_bundle,
    migrate_artifact_bundle,
)
from sentry.objectstore.migration.utils import ObjectstoreIntegrityError
from sentry.testutils.cases import TestCase
from sentry.testutils.skips import requires_objectstore

PAYLOAD = b"artifact-bundle-contents"


class ArtifactBundleObjectstoreMigrationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.bundle = self.create_artifact_bundle(use_objectstore=False, payload=PAYLOAD)

    def mock_session(self, stored: bytes = PAYLOAD) -> MagicMock:
        session = MagicMock()
        session.put.return_value = "os-key"
        session.get.side_effect = lambda *args, **kwargs: MagicMock(payload=BytesIO(stored))
        return session

    @requires_objectstore
    def test_migrates_bundle_and_deletes_legacy_file(self) -> None:
        file_id = self.bundle.file_id

        with self.captureOnCommitCallbacks(execute=True):
            migrate_artifact_bundle(self.bundle)

        self.bundle.refresh_from_db()
        assert self.bundle.file_id is None
        assert self.bundle.storage_path == f"legacy.{self.bundle.id}.{file_id}"
        assert self.bundle.checksum == sha1(PAYLOAD).hexdigest()
        assert self.bundle.file_size == len(PAYLOAD)
        assert not File.objects.filter(id=file_id).exists()
        with self.bundle.get_file() as contents:
            assert contents.read() == PAYLOAD

    def test_filestore_integrity_failure_skips_the_bundle(self) -> None:
        file = self.bundle.file
        assert file is not None
        file.update(checksum="0" * 40)
        session = self.mock_session()

        with (
            patch.object(ArtifactBundle, "get_objectstore_session", return_value=session),
            patch("sentry.utils.retries.time.sleep"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            migrate_artifact_bundle(self.bundle)

        session.put.assert_not_called()
        self.bundle.refresh_from_db()
        assert self.bundle.file_id == file.id
        assert self.bundle.storage_path is None

    def test_filestore_integrity_failure_deletes_the_bundle_when_requested(self) -> None:
        file = self.bundle.file
        assert file is not None
        file.update(checksum="0" * 40)
        ProjectArtifactBundle.objects.create(
            organization_id=self.organization.id,
            project_id=self.project.id,
            artifact_bundle=self.bundle,
        )
        session = self.mock_session()

        with (
            patch.object(ArtifactBundle, "get_objectstore_session", return_value=session),
            patch("sentry.utils.retries.time.sleep"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            migrate_artifact_bundle(self.bundle, delete_corrupt=True)

        session.put.assert_not_called()
        assert not ArtifactBundle.objects.filter(id=self.bundle.id).exists()
        assert not ProjectArtifactBundle.objects.filter(artifact_bundle_id=self.bundle.id).exists()
        assert not File.objects.filter(id=file.id).exists()

    def test_delete_corrupt_noops_when_bundle_was_replaced(self) -> None:
        source_file_id = self.bundle.file_id
        assert source_file_id is not None
        other_file = File.objects.create(name="artifact-bundle.zip")
        self.bundle.update(file=other_file)

        assert not delete_corrupt_artifact_bundle(self.bundle.id, source_file_id=source_file_id)
        assert ArtifactBundle.objects.filter(id=self.bundle.id).exists()

    def test_objectstore_integrity_failure_does_not_cut_over(self) -> None:
        session = self.mock_session(stored=b"not-the-original-contents")

        with (
            patch.object(ArtifactBundle, "get_objectstore_session", return_value=session),
            patch("sentry.utils.retries.time.sleep"),
            pytest.raises(ObjectstoreIntegrityError),
        ):
            migrate_artifact_bundle(self.bundle)

        session.delete.assert_called_with("os-key")
        self.bundle.refresh_from_db()
        assert self.bundle.file_id is not None
        assert self.bundle.storage_path is None

    def test_commit_noops_when_bundle_was_replaced(self) -> None:
        metadata = PostMigrationMetadata(storage_path="os-key", checksum="a" * 40, file_size=19)
        source_file_id = self.bundle.file_id
        assert source_file_id is not None

        # a re-upload moved the bundle to Objectstore
        self.bundle.update(file=None, storage_path="reuploaded")
        commit(self.bundle.id, metadata, source_file_id=source_file_id)
        self.bundle.refresh_from_db()
        assert self.bundle.storage_path == "reuploaded"

        # a re-upload replaced the File of the bundle
        other_file = File.objects.create(name="artifact-bundle.zip")
        self.bundle.update(file=other_file, storage_path=None)
        commit(self.bundle.id, metadata, source_file_id=source_file_id)
        self.bundle.refresh_from_db()
        assert self.bundle.file_id == other_file.id
        assert self.bundle.storage_path is None

    def test_keeps_file_still_referenced_by_another_bundle(self) -> None:
        file_id = self.bundle.file_id
        other = self.create_artifact_bundle(use_objectstore=False)
        other.update(file=self.bundle.file)

        with (
            patch.object(
                ArtifactBundle, "get_objectstore_session", return_value=self.mock_session()
            ),
            self.captureOnCommitCallbacks(execute=True),
        ):
            migrate_artifact_bundle(self.bundle)

        self.bundle.refresh_from_db()
        assert self.bundle.file_id is None
        assert self.bundle.storage_path == "os-key"
        other.refresh_from_db()
        assert other.file_id == file_id
        assert File.objects.filter(id=file_id).exists()
