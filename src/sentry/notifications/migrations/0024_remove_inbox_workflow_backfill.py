from collections import defaultdict
from datetime import UTC, datetime

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from sentry.new_migrations.migrations import CheckedMigration
from sentry.utils.query import RangeQuerySetWrapperWithProgressBar

INBOX_TYPES = (
    "inbox",
    "inboxAssignments",
    "inboxTeamAssignments",
    "inboxMentions",
    "inboxPullRequestsReady",
    "inboxInvestigations",
)

# When the 0022 and 0023 backfills ran on control in production, from the start of the first
# 0022 run to the cancellation of the 0023 run.
BACKFILL_STARTED = datetime(2026, 12, 16, 19, 40, tzinfo=UTC)
BACKFILL_ENDED = datetime(2026, 12, 17, 0, 6, tzinfo=UTC)

BATCH_SIZE = 500


def _remove_backfilled_rows(apps: StateApps, user_ids: list[int]) -> None:
    NotificationSettingOption = apps.get_model("notifications", "NotificationSettingOption")
    NotificationSettingProvider = apps.get_model("notifications", "NotificationSettingProvider")

    inbox_rows = {
        "user_id__in": user_ids,
        "scope_type": "user",
        "scope_identifier__in": user_ids,
        "type__in": INBOX_TYPES,
    }
    option_rows = NotificationSettingOption.objects.filter(**inbox_rows).values_list(
        "id", "user_id", "date_added"
    )
    provider_rows = NotificationSettingProvider.objects.filter(**inbox_rows).values_list(
        "id", "user_id", "date_added"
    )

    options_by_user: defaultdict[int, list[int]] = defaultdict(list)
    providers_by_user: defaultdict[int, list[int]] = defaultdict(list)
    # A user who saved any Inbox setting outside the backfill keeps all of their Inbox rows.
    users_who_saved: set[int] = set()
    for rows, by_user in ((option_rows, options_by_user), (provider_rows, providers_by_user)):
        for row_id, user_id, date_added in rows:
            by_user[user_id].append(row_id)
            if date_added is None or not BACKFILL_STARTED <= date_added <= BACKFILL_ENDED:
                users_who_saved.add(user_id)

    NotificationSettingOption.objects.filter(
        id__in=[
            row_id
            for user_id, ids in options_by_user.items()
            if user_id not in users_who_saved
            for row_id in ids
        ]
    ).delete()
    NotificationSettingProvider.objects.filter(
        id__in=[
            row_id
            for user_id, ids in providers_by_user.items()
            if user_id not in users_who_saved
            for row_id in ids
        ]
    ).delete()


def remove_inbox_workflow_backfill(
    apps: StateApps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    """
    Deletes the Inbox rows that 0022 and 0023 copied from issue workflow, so these users follow
    their issue workflow settings again until they save an Inbox setting themselves.
    """
    NotificationSettingOption = apps.get_model("notifications", "NotificationSettingOption")
    NotificationSettingProvider = apps.get_model("notifications", "NotificationSettingProvider")

    backfilled = (
        NotificationSettingProvider.objects.filter(type="inbox", scope_type="user"),
        NotificationSettingOption.objects.filter(type="inboxAssignments", scope_type="user"),
    )
    seen: set[int] = set()
    batch: list[int] = []
    for queryset in backfilled:
        for setting in RangeQuerySetWrapperWithProgressBar(queryset):
            if setting.user_id is None or setting.user_id in seen:
                continue
            seen.add(setting.user_id)
            batch.append(setting.user_id)
            if len(batch) >= BATCH_SIZE:
                _remove_backfilled_rows(apps, batch)
                batch = []
    if batch:
        _remove_backfilled_rows(apps, batch)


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
        ("notifications", "0023_backfill_inbox_assignments_from_workflow"),
    ]

    operations = [
        migrations.RunPython(
            remove_inbox_workflow_backfill,
            migrations.RunPython.noop,
            hints={
                "tables": [
                    "sentry_notificationsettingoption",
                    "sentry_notificationsettingprovider",
                ]
            },
        ),
    ]
