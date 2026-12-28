from datetime import date
from typing import Any

from django.db.migrations.state import StateApps

from sentry.testutils.cases import TestMigrations
from sentry.testutils.silo import control_silo_test


@control_silo_test
class BackfillInboxDeliveryMethodsTest(TestMigrations):
    app = "notifications"
    connection = "control"
    run_until = date(2026, 12, 31)
    migrate_from = "0021_rename_inbox_completion_status"
    migrate_to = "0022_backfill_inbox_delivery_methods"

    def setup_before_migration(self, apps: StateApps) -> None:
        User = apps.get_model("sentry", "User")
        self.NotificationSettingProvider = apps.get_model(
            "notifications", "NotificationSettingProvider"
        )

        def add(
            user: Any,
            type: str,
            provider: str,
            value: str,
            scope_type: str = "user",
            scope_identifier: int | None = None,
        ) -> None:
            self.NotificationSettingProvider.objects.create(
                scope_type=scope_type,
                scope_identifier=scope_identifier or user.id,
                user_id=user.id,
                type=type,
                provider=provider,
                value=value,
            )

        self.email_only = User.objects.create(username="email-only", email="a@example.com")
        add(self.email_only, "workflow", "email", "always")
        add(self.email_only, "workflow", "slack", "never")

        self.chose_inbox = User.objects.create(username="chose-inbox", email="b@example.com")
        add(self.chose_inbox, "workflow", "slack", "never")
        add(self.chose_inbox, "inbox", "slack", "always")

        self.org_override = User.objects.create(username="org-override", email="c@example.com")
        add(
            self.org_override,
            "workflow",
            "slack",
            "never",
            scope_type="organization",
            scope_identifier=1,
        )

        self.no_settings = User.objects.create(username="no-settings", email="d@example.com")

    def _inbox_providers(self, user: Any) -> dict[str, str]:
        return dict(
            self.NotificationSettingProvider.objects.filter(
                user_id=user.id, type="inbox"
            ).values_list("provider", "value")
        )

    def test_backfill(self) -> None:
        with self.subTest("copies workflow delivery methods"):
            assert self._inbox_providers(self.email_only) == {"email": "always", "slack": "never"}

        with self.subTest("keeps saved inbox delivery methods"):
            assert self._inbox_providers(self.chose_inbox) == {"slack": "always"}

        with self.subTest("ignores org-level workflow rows"):
            assert self._inbox_providers(self.org_override) == {}

        with self.subTest("skips users with no workflow rows"):
            assert self._inbox_providers(self.no_settings) == {}
