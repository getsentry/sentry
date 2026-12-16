import sentry.db.models.fields.bounded
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from sentry.new_migrations.migrations import CheckedMigration
from sentry.new_migrations.monkey.special import SafeRunSQL

# Must match the names Django generates from the Deploy model.
NEW_ENVIRONMENT_ID_INDEX = "sentry_deploy_new_environment_id_b1815a1e"
ORGANIZATION_DATE_FINISHED_INDEX = "sentry_depl_organiz_fb4bac_idx"


# A killed CONCURRENTLY build leaves an INVALID index that IF NOT EXISTS would keep.
def drop_invalid_indexes(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for name in (NEW_ENVIRONMENT_ID_INDEX, ORGANIZATION_DATE_FINISHED_INDEX):
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(
                "SELECT indisvalid FROM pg_index WHERE indexrelid = to_regclass(%s)", [name]
            )
            row = cursor.fetchone()
        if row is None:
            continue
        is_valid = row[0]
        if is_valid:
            continue
        # The drop waits for open transactions, which can outlast the statement timeout.
        schema_editor.execute("SET statement_timeout TO 0")
        schema_editor.execute(f'DROP INDEX CONCURRENTLY IF EXISTS "{name}"')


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

    is_post_deployment = True

    dependencies = [
        ("sentry", "1292_commit_swap_repository_id"),
    ]

    operations = [
        migrations.RunPython(
            drop_invalid_indexes,
            migrations.RunPython.noop,
            hints={"tables": ["sentry_deploy"]},
        ),
        migrations.SeparateDatabaseAndState(
            # Raw SQL for IF NOT EXISTS: a re-run keeps an index that already finished building.
            database_operations=[
                SafeRunSQL(
                    f'CREATE INDEX CONCURRENTLY IF NOT EXISTS "{NEW_ENVIRONMENT_ID_INDEX}" ON "sentry_deploy" ("new_environment_id")',
                    reverse_sql=f'DROP INDEX CONCURRENTLY IF EXISTS "{NEW_ENVIRONMENT_ID_INDEX}"',
                    hints={"tables": ["sentry_deploy"]},
                    # The build can outlast the statement timeout, even when run by hand.
                    use_statement_timeout=False,
                ),
                SafeRunSQL(
                    f'CREATE INDEX CONCURRENTLY IF NOT EXISTS "{ORGANIZATION_DATE_FINISHED_INDEX}" ON "sentry_deploy" ("organization_id", "date_finished")',
                    reverse_sql=f'DROP INDEX CONCURRENTLY IF EXISTS "{ORGANIZATION_DATE_FINISHED_INDEX}"',
                    hints={"tables": ["sentry_deploy"]},
                    use_statement_timeout=False,
                ),
            ],
            state_operations=[
                migrations.AlterField(
                    model_name="deploy",
                    name="new_environment_id",
                    field=sentry.db.models.fields.bounded.BoundedBigIntegerField(db_index=True),
                ),
                migrations.AddIndex(
                    model_name="deploy",
                    index=models.Index(
                        fields=["organization_id", "date_finished"],
                        name=ORGANIZATION_DATE_FINISHED_INDEX,
                    ),
                ),
            ],
        ),
    ]
