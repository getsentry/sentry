from datetime import date
from django.db.migrations.state import StateApps

from sentry.models.options.project_option import ProjectOption
from sentry.testutils.cases import TestMigrations


class DeleteTargetSampleRateProjectOptionsTest(TestMigrations):
    app = "sentry"
    run_until = date(2026, 12, 30)
    migrate_from = "1290_deploy_new_environment_id_not_null"
    migrate_to = "1291_delete_target_sample_rate_project_options"

    def setup_initial_state(self) -> None:
        self.other_project = self.create_project(organization=self.organization)

    def setup_before_migration(self, apps: StateApps) -> None:
        HistoricalProjectOption = apps.get_model("sentry", "ProjectOption")

        for project in (self.project, self.other_project):
            HistoricalProjectOption.objects.create(
                project_id=project.id, key="sentry:target_sample_rate", value=0.5
            )
        HistoricalProjectOption.objects.create(
            project_id=self.project.id, key="sentry:dynamic_sampling_biases", value=[]
        )

    def test_deletes_only_target_sample_rate(self) -> None:
        assert not ProjectOption.objects.filter(key="sentry:target_sample_rate").exists()
        assert ProjectOption.objects.filter(
            project_id=self.project.id, key="sentry:dynamic_sampling_biases"
        ).exists()
