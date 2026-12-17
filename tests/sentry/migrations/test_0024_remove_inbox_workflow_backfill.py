import importlib
from datetime import date, datetime, timedelta
from typing import Any

from django.db.migrations.state import StateApps

from sentry.testutils.cases import TestMigrations
from sentry.testutils.silo import control_silo_test

migration = importlib.import_module(
    "sentry.notifications.migrations.0024_remove_inbox_workflow_backfill"
)
BEFORE_BACKFILL = migration.BACKFILL_STARTED - timedelta(days=15)
DURING_BACKFILL = migration.BACKFILL_STARTED + timedelta(minutes=20)
AFTER_BACKFILL = migration.BACKFILL_ENDED + timedelta(days=1)


@control_silo_test
class RemoveInboxWorkflowBackfillTest(TestMigrations):
    app = "notifications"
    connection = "control"
    run_until = date(2027, 1, 8)
    migrate_from = "0023_backfill_inbox_assignments_from_workflow"
    migrate_to = "0024_remove_inbox_workflow_backfill"

    def setup_before_migration(self, apps: StateApps) -> None:
        User = apps.get_model("sentry", "User")
        self.NotificationSettingOption = apps.get_model(
            "notifications", "NotificationSettingOption"
        )
        self.NotificationSettingProvider = apps.get_model(
            "notifications", "NotificationSettingProvider"
        )

        def add_option(user: Any, type: str, value: str, date_added: datetime) -> None:
            self.NotificationSettingOption.objects.create(
                scope_type="user",
                scope_identifier=user.id,
                user_id=user.id,
                type=type,
                value=value,
                date_added=date_added,
            )

        def add_provider(
            user: Any, type: str, provider: str, value: str, date_added: datetime
        ) -> None:
            self.NotificationSettingProvider.objects.create(
                scope_type="user",
                scope_identifier=user.id,
                user_id=user.id,
                type=type,
                provider=provider,
                value=value,
                date_added=date_added,
            )

        self.backfilled = User.objects.create(username="backfilled", email="a@example.com")
        add_provider(self.backfilled, "workflow", "slack", "never", AFTER_BACKFILL)
        add_provider(self.backfilled, "inbox", "slack", "never", DURING_BACKFILL)
        add_option(self.backfilled, "workflow", "never", AFTER_BACKFILL)
        add_option(self.backfilled, "inboxAssignments", "never", DURING_BACKFILL)

        self.saved_later = User.objects.create(username="saved-later", email="b@example.com")
        add_provider(self.saved_later, "inbox", "slack", "never", DURING_BACKFILL)
        add_option(self.saved_later, "inboxMentions", "never", AFTER_BACKFILL)

        self.saved_before = User.objects.create(username="saved-before", email="c@example.com")
        add_provider(self.saved_before, "inbox", "email", "never", BEFORE_BACKFILL)

    def _inbox_settings(self, user: Any) -> set[tuple[str, str]]:
        options = self.NotificationSettingOption.objects.filter(
            user_id=user.id, type__startswith="inbox"
        ).values_list("type", "value")
        providers = self.NotificationSettingProvider.objects.filter(
            user_id=user.id, type__startswith="inbox"
        ).values_list("provider", "value")
        return {*options, *providers}

    def test_remove(self) -> None:
        with self.subTest("removes rows the backfill wrote"):
            assert self._inbox_settings(self.backfilled) == set()
            assert self.NotificationSettingOption.objects.filter(
                user_id=self.backfilled.id, type="workflow"
            ).exists()
            assert self.NotificationSettingProvider.objects.filter(
                user_id=self.backfilled.id, type="workflow"
            ).exists()

        with self.subTest("keeps every row of a user who saved Inbox after the backfill"):
            assert self._inbox_settings(self.saved_later) == {
                ("slack", "never"),
                ("inboxMentions", "never"),
            }

        with self.subTest("keeps rows saved before the backfill"):
            assert self._inbox_settings(self.saved_before) == {("email", "never")}
