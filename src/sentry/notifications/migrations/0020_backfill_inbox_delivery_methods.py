from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from sentry.new_migrations.migrations import CheckedMigration
from sentry.utils.query import RangeQuerySetWrapperWithProgressBar


def backfill_inbox_delivery_methods(
    apps: StateApps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    """
    Saves each user's issue workflow email/Slack choice as their Inbox delivery methods, so
    Inbox doesn't notify them somewhere they turned off. Inbox choices they already saved win.
    """
    NotificationSettingProvider = apps.get_model("notifications", "NotificationSettingProvider")

    workflow_providers = NotificationSettingProvider.objects.filter(
        type="workflow", scope_type="user", user_id__isnull=False
    )
    for setting in RangeQuerySetWrapperWithProgressBar(workflow_providers):
        NotificationSettingProvider.objects.get_or_create(
            scope_type="user",
            scope_identifier=setting.scope_identifier,
            user_id=setting.user_id,
            team_id=None,
            provider=setting.provider,
            type="inbox",
            defaults={"value": setting.value},
        )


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
        ("notifications", "0019_require_inbox_event_idempotency_key"),
    ]

    operations = [
        migrations.RunPython(
            backfill_inbox_delivery_methods,
            migrations.RunPython.noop,
            hints={"tables": ["sentry_notificationsettingprovider"]},
        ),
    ]
