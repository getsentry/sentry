from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from sentry.new_migrations.migrations import CheckedMigration
from sentry.utils.query import RangeQuerySetWrapperWithProgressBar

OLD_TYPE = "inboxCompletionStatus"
NEW_TYPE = "inboxInvestigations"


def rename_inbox_completion_status(
    apps: StateApps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    """
    Renames the Inbox "completion status" setting to "investigations". If a user already saved the
    new setting, that choice wins and the old row is deleted.
    """
    # The unique constraints include team_id, which is null for user settings, so the database
    # won't catch a duplicate; check for an existing new row instead.
    for model_name, extra_fields in (
        ("NotificationSettingOption", ()),
        ("NotificationSettingProvider", ("provider",)),
    ):
        model = apps.get_model("notifications", model_name)
        for setting in RangeQuerySetWrapperWithProgressBar(model.objects.filter(type=OLD_TYPE)):
            key_fields = ("scope_type", "scope_identifier", "user_id", "team_id", *extra_fields)
            already_saved = model.objects.filter(
                type=NEW_TYPE, **{field: getattr(setting, field) for field in key_fields}
            ).exists()
            if already_saved:
                model.objects.filter(id=setting.id).delete()
            else:
                model.objects.filter(id=setting.id).update(type=NEW_TYPE)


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
        ("notifications", "0020_inboxitem_is_archived"),
    ]

    operations = [
        migrations.RunPython(
            rename_inbox_completion_status,
            migrations.RunPython.noop,
            hints={
                "tables": [
                    "sentry_notificationsettingoption",
                    "sentry_notificationsettingprovider",
                ]
            },
        ),
    ]
