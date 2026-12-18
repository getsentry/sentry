from datetime import date
from typing import Any

from django.db.migrations.state import StateApps

from sentry.testutils.cases import TestMigrations
from sentry.testutils.silo import control_silo_test


@control_silo_test
class BackfillInboxAssignmentsFromWorkflowTest(TestMigrations):
    app = "notifications"
    connection = "control"
    run_until = date(2026, 12, 31)
    migrate_from = "0022_backfill_inbox_delivery_methods"
    migrate_to = "0023_backfill_inbox_assignments_from_workflow"

    def setup_before_migration(self, apps: StateApps) -> None:
        User = apps.get_model("sentry", "User")
        self.NotificationSettingOption = apps.get_model(
            "notifications", "NotificationSettingOption"
        )

        def add(
            user: Any,
            type: str,
            value: str,
            scope_type: str = "user",
            scope_identifier: int | None = None,
        ) -> None:
            self.NotificationSettingOption.objects.create(
                scope_type=scope_type,
                scope_identifier=scope_identifier or user.id,
                user_id=user.id,
                type=type,
                value=value,
            )

        self.workflow_off = User.objects.create(username="workflow-off", email="a@example.com")
        add(self.workflow_off, "workflow", "never")

        self.workflow_on = User.objects.create(username="workflow-on", email="b@example.com")
        add(self.workflow_on, "workflow", "subscribe_only")

        self.chose_inbox = User.objects.create(username="chose-inbox", email="c@example.com")
        add(self.chose_inbox, "workflow", "never")
        add(self.chose_inbox, "inboxAssignments", "always")

        self.org_override = User.objects.create(username="org-override", email="d@example.com")
        add(self.org_override, "workflow", "never", scope_type="organization", scope_identifier=1)

        self.no_settings = User.objects.create(username="no-settings", email="e@example.com")

    def _inbox_options(self, user: Any) -> dict[str, str]:
        return dict(
            self.NotificationSettingOption.objects.filter(
                user_id=user.id, type__startswith="inbox"
            ).values_list("type", "value")
        )

    def test_backfill(self) -> None:
        with self.subTest("turns off issue assignments when workflow is off"):
            assert self._inbox_options(self.workflow_off) == {"inboxAssignments": "never"}

        with self.subTest("leaves the default when workflow is on"):
            assert self._inbox_options(self.workflow_on) == {}

        with self.subTest("keeps saved inbox settings"):
            assert self._inbox_options(self.chose_inbox) == {"inboxAssignments": "always"}

        with self.subTest("ignores org-level workflow rows"):
            assert self._inbox_options(self.org_override) == {}

        with self.subTest("skips users with no workflow rows"):
            assert self._inbox_options(self.no_settings) == {}
