from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from sentry.new_migrations.migrations import CheckedMigration
from sentry.utils.iterators import chunked
from sentry.utils.query import RangeQuerySetWrapperWithProgressBar

BATCH_SIZE = 1000


def delete_target_sample_rate_options(
    apps: StateApps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    """
    Deletes the project sample rates of custom dynamic sampling. Nothing reads or writes
    the option any more, so the project option cache is left to drop the key on its next
    reload.
    """
    ProjectOption = apps.get_model("sentry", "ProjectOption")

    options = RangeQuerySetWrapperWithProgressBar(
        ProjectOption.objects.filter(key="sentry:target_sample_rate"), step=BATCH_SIZE
    )
    for batch in chunked(options, BATCH_SIZE):
        ProjectOption.objects.filter(id__in=[option.id for option in batch]).delete()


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
        ("sentry", "1278_drop_custominboundfilter_updated_by_service_account"),
    ]

    operations = [
        migrations.RunPython(
            delete_target_sample_rate_options,
            migrations.RunPython.noop,
            hints={"tables": ["sentry_projectoptions"]},
        ),
    ]
