import hashlib

import click
from django.db import IntegrityError, migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from sentry.new_migrations.migrations import CheckedMigration
from sentry.silo.safety import unguarded_write
from sentry.utils.query import RangeQuerySetWrapperWithProgressBar

BATCH_SIZE = 1000


def backfill_hashed_token(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """
    Tokens created before hashing have no hashed_token until they're next used,
    so a token can't be looked up by hash alone. Fill in the rest.
    """
    ApiToken = apps.get_model("sentry", "ApiToken")
    filled = skipped = 0

    for token in RangeQuerySetWrapperWithProgressBar(
        ApiToken.objects.filter(hashed_token__isnull=True).only("id", "token"),
        step=BATCH_SIZE,
    ):
        hashed_token = hashlib.sha256(token.token.encode()).hexdigest()
        try:
            # No outbox is written, so the cell replicas keep a null hash. Cells
            # still accept those tokens by plaintext, and revocation reads control.
            # CheckedMigration isn't atomic, so each update commits on its own.
            # Authentication may have filled the hash in since the row was read.
            with unguarded_write(using=schema_editor.connection.alias):
                filled += ApiToken.objects.filter(id=token.id, hashed_token__isnull=True).update(
                    hashed_token=hashed_token
                )
        except IntegrityError:
            # Another token already holds this hash. Left for a person to look at;
            # only the id is printed, never the token.
            skipped += 1
            click.echo(f"Skipped token {token.id}: its hash is already in use")

    click.echo(f"Backfilled {filled} token(s), skipped {skipped}")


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
            backfill_hashed_token,
            migrations.RunPython.noop,
            hints={"tables": ["sentry_apitoken"]},
        ),
    ]
