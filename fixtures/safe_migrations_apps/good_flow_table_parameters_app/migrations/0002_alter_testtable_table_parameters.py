import sentry.new_migrations.operations
from sentry.new_migrations.migrations import CheckedMigration


class Migration(CheckedMigration):
    dependencies = [
        ("good_flow_table_parameters_app", "0001_initial"),
    ]

    operations = [
        sentry.new_migrations.operations.AlterModelTableParameters(
            name="testtable",
            table_parameters={
                "autovacuum_vacuum_scale_factor": 0.05,
                "toast.vacuum_truncate": False,
                "vacuum_index_cleanup": "off",
            },
        ),
    ]
