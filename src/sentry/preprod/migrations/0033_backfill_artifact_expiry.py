from datetime import timedelta

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.db.models import F

from sentry import options
from sentry.new_migrations.migrations import CheckedMigration
from sentry.preprod.retention import DEFAULT_RETENTION_DAYS, MAX_RETENTION_DAYS

BATCH_SIZE = 1000


def backfill_artifact_expiry(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """
    Gives an expiry to the artifacts created before the expiry columns existed.

    Only self-hosted has any: SaaS and single-tenant ran a backfill job in getsentry, and
    every artifact created since gets an expiry. Self-hosted has no per-organization
    retention, so the expiry comes from the install-wide retention, as it does when an
    artifact is created there.
    """
    PreprodArtifact = apps.get_model("preprod", "PreprodArtifact")

    retention_days = min(
        options.get("system.event-retention-days") or DEFAULT_RETENTION_DAYS, MAX_RETENTION_DAYS
    )
    expiry = F("date_added") + timedelta(days=retention_days)

    after_id = 0
    while True:
        batch = list(
            PreprodArtifact.objects.filter(id__gt=after_id, date_expires__isnull=True)
            .order_by("id")
            .values_list("id", "preprodsnapshotmetrics__id")[:BATCH_SIZE]
        )
        if not batch:
            return

        # A snapshot has no size analysis, so it has no `date_size_analysis_expires`.
        snapshot_ids = [id for id, snapshot_metrics_id in batch if snapshot_metrics_id is not None]
        build_ids = [id for id, snapshot_metrics_id in batch if snapshot_metrics_id is None]
        PreprodArtifact.objects.filter(id__in=snapshot_ids).update(date_expires=expiry)
        PreprodArtifact.objects.filter(id__in=build_ids).update(
            date_expires=expiry, date_size_analysis_expires=expiry
        )

        after_id = batch[-1][0]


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
        ("preprod", "0032_add_artifact_date_expires_index"),
    ]

    operations = [
        migrations.RunPython(
            backfill_artifact_expiry,
            migrations.RunPython.noop,
            hints={"tables": ["sentry_preprodartifact"]},
        ),
    ]
