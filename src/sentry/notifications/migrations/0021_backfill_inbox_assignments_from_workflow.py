from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from sentry.new_migrations.migrations import CheckedMigration
from sentry.utils.query import RangeQuerySetWrapperWithProgressBar


def backfill_inbox_assignments_from_workflow(
    apps: StateApps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    """
    Turns off Inbox issue assignment notifications for users who turned off issue workflow
    notifications, since automatic assignments (such as through code owners) can be noisy. Every
    other Inbox category keeps its default, and Inbox choices users already saved win. Team
    assignments are off by default, so only the user's own assignments are saved.
    """
    NotificationSettingOption = apps.get_model("notifications", "NotificationSettingOption")

    workflow_off = NotificationSettingOption.objects.filter(
        type="workflow", scope_type="user", user_id__isnull=False, value="never"
    )
    for setting in RangeQuerySetWrapperWithProgressBar(workflow_off):
        NotificationSettingOption.objects.get_or_create(
            scope_type="user",
            scope_identifier=setting.scope_identifier,
            user_id=setting.user_id,
            team_id=None,
            type="inboxAssignments",
            defaults={"value": "never"},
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
        ("notifications", "0020_backfill_inbox_delivery_methods"),
    ]

    operations = [
        migrations.RunPython(
            backfill_inbox_assignments_from_workflow,
            migrations.RunPython.noop,
            hints={"tables": ["sentry_notificationsettingoption"]},
        ),
    ]
