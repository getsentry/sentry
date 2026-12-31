import django.db.models.deletion
from django.db import migrations, models

import sentry.db.models.fields.foreignkey
from sentry.new_migrations.migrations import CheckedMigration
from sentry.new_migrations.monkey.models import SafeDeleteModel
from sentry.new_migrations.monkey.state import DeletionAction


class Migration(CheckedMigration):
    # This flag is used to mark that a migration shouldn't be automatically run in production.
    # This should only be used for operations where it's safe to run the migration after your
    # code has deployed. So this should not be used for most operations that alter the schema
    # of a table.
    # Here are some things that make sense to mark as post deployment:
    # - Large data migrations. Typically we want these to be run manually so that they can be
    #   monitored and not block the deploy for a long period of time while they run.
    # - Adding indexes to large tables. Since this can take a long time, we'd generally prefer to
    #   run this outside deployments so that we don't block them. Note that while adding an index
    #   is a schema change, it's completely safe to run the operation after the code has deployed.
    # Once deployed, run these manually via: https://develop.sentry.dev/database-migrations/#migration-deployment

    is_post_deployment = False

    dependencies = [
        ("investigations", "0021_workflow_run_event"),
    ]

    operations = [
        migrations.AlterField(
            model_name="investigationorchestrationrun",
            name="investigation",
            field=models.OneToOneField(
                db_constraint=False,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="orchestration_run",
                to="notebooks.notebook",
            ),
        ),
        migrations.AlterField(
            model_name="investigationorchestrationrun",
            name="seer_run",
            field=models.OneToOneField(
                db_constraint=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="investigation_orchestration_run",
                to="seer.seerrun",
            ),
        ),
        migrations.AlterField(
            model_name="investigationorchestrationevent",
            name="orchestration_run",
            field=sentry.db.models.fields.foreignkey.FlexibleForeignKey(
                db_constraint=False,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="events",
                to="investigations.investigationorchestrationrun",
            ),
        ),
        migrations.AlterField(
            model_name="investigationorchestrationcommand",
            name="orchestration_run",
            field=sentry.db.models.fields.foreignkey.FlexibleForeignKey(
                db_constraint=False,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="commands",
                to="investigations.investigationorchestrationrun",
            ),
        ),
        SafeDeleteModel(
            name="InvestigationOrchestrationEvent",
            deletion_action=DeletionAction.MOVE_TO_PENDING,
        ),
        SafeDeleteModel(
            name="InvestigationOrchestrationCommand",
            deletion_action=DeletionAction.MOVE_TO_PENDING,
        ),
        SafeDeleteModel(
            name="InvestigationOrchestrationRun",
            deletion_action=DeletionAction.MOVE_TO_PENDING,
        ),
    ]
