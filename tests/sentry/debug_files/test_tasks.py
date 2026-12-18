from datetime import UTC, datetime

from sentry.debug_files.artifact_index import debug_id_key, get_store
from sentry.debug_files.tasks import write_artifact_bundle_debug_ids
from sentry.models.artifactbundle import ProjectArtifactBundle
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.utils.kvstore.models import KVEntry

DATE = datetime(2020, 1, 1, tzinfo=UTC)


class WriteArtifactBundleDebugIdsTest(TestCase):
    def create_linked_bundle(self) -> int:
        artifact_bundle = self.create_artifact_bundle(self.organization, date_last_modified=DATE)
        ProjectArtifactBundle.objects.create(
            organization_id=self.organization.id,
            project_id=self.project.id,
            artifact_bundle=artifact_bundle,
        )
        return artifact_bundle.id

    @override_options({"sourcemaps.artifact-bundles.kv-write-debug-ids": True})
    def test_writes_debug_ids_from_stored_bundle(self) -> None:
        artifact_bundle_id = self.create_linked_bundle()

        write_artifact_bundle_debug_ids(artifact_bundle_id)

        key = debug_id_key(
            self.organization.id,
            self.project.id,
            "eb6e60f1-65ff-4f6f-adff-f1bbeded627b",
            DATE,
            artifact_bundle_id,
        )
        assert [k for k, _ in get_store().scan("")] == [key]

    @override_options({"sourcemaps.artifact-bundles.kv-write-debug-ids": True})
    def test_deleted_bundle(self) -> None:
        write_artifact_bundle_debug_ids(12345)

        assert not KVEntry.objects.exists()

    def test_option_off(self) -> None:
        write_artifact_bundle_debug_ids(self.create_linked_bundle())

        assert not KVEntry.objects.exists()
