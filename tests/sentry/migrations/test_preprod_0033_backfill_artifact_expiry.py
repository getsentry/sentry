from datetime import date, timedelta

from django.db.migrations.state import StateApps
from django.utils import timezone

from sentry.silo.safety import unguarded_write
from sentry.testutils.cases import TestMigrations


class BackfillArtifactExpiryTest(TestMigrations):
    app = "preprod"
    run_until = date(2026, 12, 31)
    migrate_from = "0032_add_artifact_date_expires_index"
    migrate_to = "0033_backfill_artifact_expiry"

    def setup_before_migration(self, apps: StateApps) -> None:
        PreprodArtifact = apps.get_model("preprod", "PreprodArtifact")
        with unguarded_write(using="default"):
            organization = apps.get_model("sentry", "Organization").objects.create(slug="org-slug")
        project = apps.get_model("sentry", "Project").objects.create(
            organization_id=organization.id, slug="project-slug"
        )

        self.date_added = timezone.now() - timedelta(days=10)
        self.build = PreprodArtifact.objects.create(project=project)
        self.snapshot = PreprodArtifact.objects.create(project=project)
        apps.get_model("preprod", "PreprodSnapshotMetrics").objects.create(
            preprod_artifact=self.snapshot
        )
        PreprodArtifact.objects.filter(id__in=[self.build.id, self.snapshot.id]).update(
            date_added=self.date_added
        )

        self.stamped_expiry = timezone.now() + timedelta(days=300)
        self.stamped = PreprodArtifact.objects.create(
            project=project,
            date_expires=self.stamped_expiry,
            date_size_analysis_expires=self.stamped_expiry,
        )

    def test_backfill(self) -> None:
        PreprodArtifact = self.apps.get_model("preprod", "PreprodArtifact")
        # With no event retention set, as on a default self-hosted install, it is 90 days.
        expected_expiry = self.date_added + timedelta(days=90)

        with self.subTest("build"):
            build = PreprodArtifact.objects.get(id=self.build.id)
            assert build.date_expires == expected_expiry
            assert build.date_size_analysis_expires == expected_expiry

        with self.subTest("snapshot"):
            snapshot = PreprodArtifact.objects.get(id=self.snapshot.id)
            assert snapshot.date_expires == expected_expiry
            assert snapshot.date_size_analysis_expires is None

        with self.subTest("already stamped"):
            stamped = PreprodArtifact.objects.get(id=self.stamped.id)
            assert stamped.date_expires == self.stamped_expiry
            assert stamped.date_size_analysis_expires == self.stamped_expiry
