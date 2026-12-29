from datetime import date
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
    run_until = date(2026, 12, 29)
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

        def create(environment_id: int) -> Any:
            return Deploy.objects.create(
                organization_id=self.organization.id,
                release_id=self.release.id,
                environment_id=environment_id,
            )

        self.before_resume = [create(1), create(2)]
        Deploy.objects.filter(id=self.before_resume[0].id).update(new_environment_id=101)
        Deploy.objects.filter(id=self.before_resume[1].id).update(new_environment_id=102)

        self.pending = [create(3), create(4), create(5)]

        self.already_synced = create(10)
        Deploy.objects.filter(id=self.already_synced.id).update(new_environment_id=10)

        self.stale_shadow = create(20)
        Deploy.objects.filter(id=self.stale_shadow.id).update(new_environment_id=1020)

        self.redis_client.set(migration.RESUME_ID_KEY, self.pending[0].id, ex=60)

        # Historical models skip Deploy.save(), so these start out null.
        assert all(row.new_environment_id is None for row in self.pending)

    def test_backfills_from_the_resume_id(self) -> None:
        for row in self.before_resume:
            row.refresh_from_db()
        skipped_values = [row.new_environment_id for row in self.before_resume]
        assert skipped_values == [101, 102]

        rows = [*self.pending, self.already_synced, self.stale_shadow]
        for row in rows:
            row.refresh_from_db()
            assert row.new_environment_id == row.environment_id

        assert self.redis_client.get(migration.RESUME_ID_KEY) is None
