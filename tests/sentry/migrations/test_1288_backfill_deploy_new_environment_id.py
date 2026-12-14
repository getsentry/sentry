from typing import Any
import importlib
from unittest import mock

from django.db.migrations.state import StateApps
from sentry.testutils.cases import TestMigrations
from sentry.utils.redis import redis_clusters

# A leading digit is legal in a module name but not in the dotted path mock.patch parses,
# so the module has to be imported by hand to patch anything on it.
migration = importlib.import_module("sentry.migrations.1288_backfill_deploy_new_environment_id")


class BackfillDeployNewEnvironmentIdTest(TestMigrations):
    app = "sentry"
    migrate_from = "1287_add_issue_operation_failure_reason"
    migrate_to = "1288_backfill_deploy_new_environment_id"

    def setUp(self) -> None:
        self.redis_client = redis_clusters.get("default")
        self.redis_client.delete(migration.RESUME_ID_KEY)
        with mock.patch.object(migration, "BATCH_SIZE", 2):
            super().setUp()

    def setup_initial_state(self) -> None:
        self.release = self.create_release(project=self.project)

    def setup_before_migration(self, apps: StateApps) -> None:
        Deploy = apps.get_model("sentry", "Deploy")

        def create(environment_id: int) -> Any:
            return Deploy.objects.create(
                organization_id=self.organization.id,
                release_id=self.release.id,
                environment_id=environment_id,
            )

        self.pending = [create(environment_id) for environment_id in range(1, 6)]

        self.already_synced = create(10)
        Deploy.objects.filter(id=self.already_synced.id).update(new_environment_id=10)

        self.stale_shadow = create(20)
        Deploy.objects.filter(id=self.stale_shadow.id).update(new_environment_id=1020)

        # Historical models skip Deploy.save(), so these start out null.
        assert all(row.new_environment_id is None for row in self.pending)

    def test_backfills_every_row_out_of_sync(self) -> None:
        rows = [*self.pending, self.already_synced, self.stale_shadow]
        for row in rows:
            row.refresh_from_db()
            assert row.new_environment_id == row.environment_id

        assert self.redis_client.get(migration.RESUME_ID_KEY) is None


class BackfillDeployNewEnvironmentIdResumeTest(TestMigrations):
    app = "sentry"
    migrate_from = "1287_add_issue_operation_failure_reason"
    migrate_to = "1288_backfill_deploy_new_environment_id"

    def setUp(self) -> None:
        self.redis_client = redis_clusters.get("default")
        with mock.patch.object(migration, "BATCH_SIZE", 2):
            super().setUp()

    def setup_initial_state(self) -> None:
        self.release = self.create_release(project=self.project)

    def setup_before_migration(self, apps: StateApps) -> None:
        Deploy = apps.get_model("sentry", "Deploy")
        self.rows = [
            Deploy.objects.create(
                organization_id=self.organization.id,
                release_id=self.release.id,
                environment_id=environment_id,
            )
            for environment_id in range(1, 6)
        ]
        Deploy.objects.filter(id=self.rows[0].id).update(new_environment_id=101)
        Deploy.objects.filter(id=self.rows[1].id).update(new_environment_id=102)
        self.redis_client.set(migration.RESUME_ID_KEY, self.rows[2].id, ex=60)

    def test_resumes_from_the_stored_id_and_clears_it(self) -> None:
        for row in self.rows:
            row.refresh_from_db()

        assert [row.new_environment_id for row in self.rows] == [101, 102, 3, 4, 5]
        assert self.redis_client.get(migration.RESUME_ID_KEY) is None
