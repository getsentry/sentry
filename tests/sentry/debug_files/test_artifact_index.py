from datetime import UTC, datetime, timedelta

from django.utils import timezone

from sentry.debug_files.artifact_index import DEBUG_IDS, debug_id_key, get_store, write_debug_ids
from sentry.models.artifactbundle import ProjectArtifactBundle
from sentry.testutils.cases import TestCase
from sentry.utils.kvstore.models import KVEntry

DEBUG_ID = "eb6e60f1-65ff-4f6f-adff-f1bbeded627b"
DATE = datetime(2020, 1, 1, tzinfo=UTC)


def test_debug_id_key() -> None:
    assert debug_id_key(1, 2, DEBUG_ID, DATE, 3) == (
        "artifact_index/d/1/2/eb6e60f165ff4f6fadfff1bbeded627b/fffa64f73e05bfff/fffffffffffffffc"
    )


def test_debug_id_key_sorts_newest_first() -> None:
    keys = [
        debug_id_key(1, 2, DEBUG_ID, DATE, 3),
        debug_id_key(1, 2, DEBUG_ID, DATE, 300),
        debug_id_key(1, 2, DEBUG_ID, DATE + timedelta(microseconds=1), 3),
    ]
    assert sorted(keys) == [keys[2], keys[1], keys[0]]


class WriteDebugIdsTest(TestCase):
    def test_writes_every_linked_project(self) -> None:
        other_project = self.create_project(organization=self.organization)
        artifact_bundle = self.create_artifact_bundle(self.organization, date_last_modified=DATE)
        for project in (self.project, other_project):
            ProjectArtifactBundle.objects.create(
                organization_id=self.organization.id,
                project_id=project.id,
                artifact_bundle=artifact_bundle,
            )

        write_debug_ids(artifact_bundle, {DEBUG_ID})

        org_prefix = f"{DEBUG_IDS}{self.organization.id}/"
        assert {key for key, _ in get_store().scan(org_prefix)} == {
            debug_id_key(self.organization.id, project.id, DEBUG_ID, DATE, artifact_bundle.id)
            for project in (self.project, other_project)
        }
        # The TTL is `artifact_bundle_retention()`, 97 days by default.
        for entry in KVEntry.objects.all():
            assert entry.expires_at > timezone.now() + timedelta(days=90)
