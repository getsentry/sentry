from __future__ import annotations

from sentry.models.files.file import File
from sentry.runner.commands.migrate_artifactbundles_to_objectstore import (
    migrate_artifactbundles_to_objectstore,
)
from sentry.testutils.cases import CliTestCase
from sentry.testutils.skips import requires_objectstore


class MigrateArtifactBundlesToObjectstoreCliTest(CliTestCase):
    command = migrate_artifactbundles_to_objectstore

    @requires_objectstore
    def test_migrates_legacy_artifact_bundles_end_to_end(self) -> None:
        first = self.create_artifact_bundle(use_objectstore=False, payload=b"first")
        second = self.create_artifact_bundle(use_objectstore=False, payload=b"second")
        already_migrated = self.create_artifact_bundle(use_objectstore=True, payload=b"third")
        first_file_id = first.file_id
        second_file_id = second.file_id
        storage_path = already_migrated.storage_path

        with self.captureOnCommitCallbacks(execute=True):
            rv = self.invoke()

        assert rv.exit_code == 0
        assert "Migrated 2 artifact bundle(s)." in rv.output

        first.refresh_from_db()
        second.refresh_from_db()
        already_migrated.refresh_from_db()
        assert not first.file_id
        assert not second.file_id
        assert first.storage_path
        assert second.storage_path
        assert already_migrated.storage_path == storage_path
        assert not File.objects.filter(id=first_file_id).exists()
        assert not File.objects.filter(id=second_file_id).exists()
        with first.get_file() as contents:
            assert contents.read() == b"first"
